// The shared code index behind wf-tools' `find_references` and
// `find_definition` (workflow/code_index.py is its client).
//
//   node code_index.mjs <state dir>
//
// One daemon per user. Loading a large repo takes several seconds and a few GB,
// so it is done once and shared, where one per agent would not fit in memory.
//
// Every worktree of a repo is answered from here. A worktree is a map from path
// to git blob id, read from git before each question, uncommitted edits
// included; parsed files are kept by path and blob id, so a second worktree
// costs only the files that differ. All worktrees are given the paths of the
// main checkout: its node_modules, workspace links included, then serves all
// of them, and nothing is written to any.
//
// Each worktree is ONE TypeScript program holding every source file, whatever
// tsconfig it belongs to. tsserver keeps a program per tsconfig, and where many
// apps include the same package it repeats each search in every one (30 s after
// a switch of worktree in notes-graph, for 7 programs). Imports are still
// resolved with the options of the importing file's own tsconfig.
//
// The TypeScript used is the repo's own node_modules/typescript.
//
// Protocol: one JSON object per line each way over a Unix socket, then the
// connection closes. {"op": "references" | "definitions" | "status" | "ping" |
// "stop", ...} in; {"ok": true, ...} or {"ok": false, "error": "..."} out.
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import { createConnection, createServer } from 'node:net';
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { promisify } from 'node:util';
import { setFlagsFromString } from 'node:v8';
import { runInNewContext } from 'node:vm';

const run = promisify(execFile);

setFlagsFromString('--expose-gc');
const collectGarbage = runInNewContext('gc');

const IDLE_MS = Number(process.env.WF_CODE_INDEX_IDLE_MS ?? 20 * 60_000);
// Worktrees kept loaded; the one asked about longest ago goes first.
const MAX_VIEWS = Number(process.env.WF_CODE_INDEX_VIEWS ?? 3);
// Above this, worktrees are unloaded after the answer, the oldest first.
const MAX_HEAP_MB = Number(process.env.WF_CODE_INDEX_MAX_HEAP_MB ?? 4500);
// Bigger files are generated or bundled.
const MAX_JS_BYTES = 500_000;
const MAX_LISTED = 40;
const INDEXED = /\.(?:[cm]?tsx?|[cm]?jsx?|json)$/;
const CODE = /\.(?:[cm]?tsx?|[cm]?jsx?)$/;
const JS = /\.[cm]?jsx?$/;

class IndexError extends Error {}

const log = (...parts) => console.log(new Date().toISOString(), ...parts);

async function git(cwd, ...args) {
  try {
    const { stdout } = await run('git', ['-C', cwd, ...args], {
      encoding: 'utf8',
      maxBuffer: 1 << 28,
    });
    return stdout;
  } catch (error) {
    // `git grep` exits 1 when nothing matches.
    if (error.code === 1 && args[0] === 'grep') return '';
    throw new IndexError(
      `git ${args[0]} failed: ${(error.stderr || error.message).trim()}`
    );
  }
}

const zsplit = text => text.split('\0').filter(Boolean);

const blobId = data =>
  createHash('sha1').update(`blob ${data.length}\0`).update(data).digest('hex');

/** A worktree's regular file, or null when it is gone, a link or a folder. */
function readPlain(path) {
  try {
    return fs.lstatSync(path).isFile() ? fs.readFileSync(path) : null;
  } catch (error) {
    if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null;
    throw error;
  }
}

/** path -> git blob id of each source file, as the worktree has it now. */
async function worktreeFiles(root) {
  const [tracked, dirty, untracked] = await Promise.all([
    git(root, 'ls-files', '-s', '-z'),
    git(root, 'diff-files', '--name-only', '-z'),
    git(root, 'ls-files', '-o', '--exclude-standard', '-z'),
  ]);
  const files = new Map();
  for (const entry of zsplit(tracked)) {
    const [meta, path] = entry.split('\t');
    const [mode, id] = meta.split(' ');
    if (mode.startsWith('100') && INDEXED.test(path)) files.set(path, id);
  }
  for (const path of [...zsplit(dirty), ...zsplit(untracked)]) {
    if (!INDEXED.test(path)) continue;
    const data = readPlain(join(root, path));
    if (data) files.set(path, blobId(data));
    else files.delete(path);
  }
  return files;
}

// -------------------------------------------------------------- declarations

/** Every named declaration in a file, with where its name and body are. */
function declarationsIn(ts, file, text) {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const found = new Map();
  const scopeIds = new Map();
  const idOf = node => {
    if (!scopeIds.has(node)) scopeIds.set(node, scopeIds.size);
    return scopeIds.get(node);
  };
  const kindOf = node => {
    if (ts.isClassLike(node)) return 'class';
    if (ts.isInterfaceDeclaration(node)) return 'interface';
    if (ts.isTypeAliasDeclaration(node)) return 'type';
    if (ts.isEnumDeclaration(node)) return 'enum';
    if (ts.isEnumMember(node)) return 'enum member';
    if (ts.isModuleDeclaration(node)) return 'namespace';
    if (ts.isMethodDeclaration(node) || ts.isMethodSignature(node)) return 'method';
    if (ts.isGetAccessor(node) || ts.isSetAccessor(node)) return 'accessor';
    if (ts.isFunctionLike(node)) return 'function';
    if (ts.isVariableDeclaration(node)) return 'variable';
    if (
      ts.isPropertyDeclaration(node) ||
      ts.isPropertySignature(node) ||
      ts.isPropertyAssignment(node) ||
      ts.isParameterPropertyDeclaration(node, node.parent)
    ) {
      return 'property';
    }
    return null;
  };
  const lineOf = position => source.getLineAndCharacterOfPosition(position).line + 1;

  // `scope` identifies the symbol table a name lands in: overloads, accessor
  // pairs and merged interfaces share one and are one symbol.
  const visit = (node, path, scope) => {
    const kind = kindOf(node);
    const name =
      kind &&
      node.name &&
      (ts.isIdentifier(node.name) ||
        ts.isPrivateIdentifier(node.name) ||
        ts.isStringLiteralLike(node.name))
        ? node.name
        : null;
    if (name) {
      path = [...path, name.text];
      const isStatic =
        ts.canHaveModifiers(node) &&
        ts.getModifiers(node)?.some(m => m.kind === ts.SyntaxKind.StaticKeyword);
      scope = `${scope}/${isStatic ? 'static ' : ''}${name.text}`;
      const at = source.getLineAndCharacterOfPosition(name.getStart(source));
      const whole =
        ts.isVariableDeclaration(node) && ts.isVariableStatement(node.parent.parent)
          ? node.parent.parent
          : node;
      const known = found.get(scope);
      if (known) {
        known.lines.push(at.line + 1);
        known.endLine = Math.max(known.endLine, lineOf(whole.getEnd()));
      } else {
        found.set(scope, {
          file,
          path,
          kind,
          line: at.line + 1,
          offset: at.character + 1,
          lines: [at.line + 1],
          startLine: lineOf(whole.getStart(source)),
          endLine: lineOf(whole.getEnd()),
        });
      }
    } else if (ts.isBlock(node) || ts.isObjectLiteralExpression(node)) {
      scope = `${scope}#${idOf(node)}`;
    }
    ts.forEachChild(node, child => visit(child, path, scope));
  };
  visit(source, [], '');
  return [...found.values()];
}

/** What a reference does there: call, import, type, declaration or other. */
function kindOfUse(ts, source, position) {
  let node = source;
  for (;;) {
    const child = ts.forEachChild(node, c =>
      c.getStart(source) <= position && position < c.end ? c : undefined
    );
    if (!child) break;
    node = child;
  }
  if (ts.findAncestor(node, ts.isImportDeclaration)) {
    return 'import';
  }
  if (ts.findAncestor(node, ts.isExportSpecifier)) return 'export';
  let callee = node;
  if (ts.isPropertyAccessExpression(node.parent) && node.parent.name === node) {
    callee = node.parent;
  }
  while (
    ts.isNonNullExpression(callee.parent) ||
    ts.isParenthesizedExpression(callee.parent)
  ) {
    callee = callee.parent;
  }
  const parent = callee.parent;
  if (
    (ts.isCallExpression(parent) || ts.isNewExpression(parent)) &&
    parent.expression === callee
  ) {
    return ts.isNewExpression(parent) ? 'new' : 'call';
  }
  if (ts.isJsxOpeningLikeElement(parent) && parent.tagName === callee) return 'jsx';
  if (ts.isPartOfTypeNode(node)) return 'type';
  return 'other';
}

// ----------------------------------------------------------------- worktrees

/** The folder of a repo-relative path; '' is the repo's root. */
const parentOf = path => (dirname(path) === '.' ? '' : dirname(path));

/** One worktree of a repo as a TypeScript program, under the main checkout's paths. */
class View {
  constructor(repo, root) {
    this.repo = repo;
    this.root = root;
    this.files = new Map();
    this.version = 0;
    this.service = repo.ts.createLanguageService(this.host(), repo.registry(this));
  }

  /** Take over the worktree's present files; returns how many differ. */
  async sync() {
    const files = await worktreeFiles(this.root);
    let changed = 0;
    let structure = !this.version;
    for (const [path, id] of files) {
      const before = this.files.get(path);
      if (before === id) continue;
      changed++;
      if (!before || /(?:^|\/)(?:package|tsconfig[^/]*)\.json$/.test(path)) structure = true;
    }
    for (const path of this.files.keys()) {
      if (files.has(path)) continue;
      changed++;
      structure = true;
    }
    this.files = files;
    if (changed || structure) this.version++;
    if (structure) this.restructure();
    return changed;
  }

  /** Work out what depends on which files there are, not on what they say. */
  restructure() {
    const { ts, main } = this.repo;
    // Folder -> the folders in it.
    this.folders = new Map([['', new Set()]]);
    for (const path of this.files.keys()) {
      for (let folder = parentOf(path); !this.folders.has(folder); folder = parentOf(folder)) {
        this.folders.set(folder, new Set());
      }
    }
    for (const folder of this.folders.keys()) {
      if (folder) this.folders.get(parentOf(folder)).add(basename(folder));
    }

    this.roots = [];
    for (const path of this.files.keys()) {
      if (!CODE.test(path)) continue;
      if (JS.test(path) && this.sizeOf(path) > MAX_JS_BYTES) continue;
      this.roots.push(join(main, path));
    }

    // Packages of this worktree that the installed node_modules doesn't link.
    this.unlinked = new Map();
    for (const path of this.files.keys()) {
      if (!path.endsWith('/package.json')) continue;
      let name;
      try {
        ({ name } = JSON.parse(this.read(path)));
      } catch {
        continue;
      }
      if (typeof name !== 'string' || !/^(?:@[\w.-]+\/)?[\w-][\w.-]*$/.test(name)) continue;
      const link = join(main, 'node_modules', name);
      if (!fs.existsSync(link)) this.unlinked.set(link, join(main, dirname(path)));
    }

    this.configs = new Map();
    this.resolutions = new Map();
    this.typeRoots = new Set([join(main, 'node_modules/@types')]);
    let jsx;
    for (const path of this.files.keys()) {
      if (!/(?:^|\/)tsconfig\.json$/.test(path)) continue;
      const options = this.configOptions(parentOf(path));
      for (const dir of options.typeRoots ?? []) this.typeRoots.add(dir);
      jsx ??= options.jsx;
    }
    this.options = {
      target: ts.ScriptTarget.ESNext,
      module: ts.ModuleKind.ESNext,
      moduleResolution: ts.ModuleResolutionKind.Bundler,
      jsx: jsx ?? ts.JsxEmit.Preserve,
      typeRoots: [...this.typeRoots],
      strict: true,
      allowJs: true,
      checkJs: false,
      noEmit: true,
      skipLibCheck: true,
      esModuleInterop: true,
      resolveJsonModule: true,
      experimentalDecorators: true,
      allowImportingTsExtensions: true,
    };
  }

  /** The compiler options for files in `folder`, from the nearest tsconfig. */
  configOptions(folder) {
    const { ts, main } = this.repo;
    if (this.configs.has(folder)) return this.configs.get(folder);
    let options;
    const path = folder ? `${folder}/tsconfig.json` : 'tsconfig.json';
    if (this.files.has(path)) {
      const host = {
        useCaseSensitiveFileNames: true,
        fileExists: p => this.fileExists(p),
        readFile: p => this.readFile(p),
        readDirectory: () => [],
      };
      const parse = file => {
        const { config } = ts.readConfigFile(file, host.readFile);
        return ts.parseJsonConfigFileContent(config ?? {}, host, dirname(file), undefined, file);
      };
      let parsed = parse(join(main, path));
      // One that only points at others beside it (tsconfig.app.json, say).
      if (parsed.raw?.files?.length === 0 && !parsed.raw.include?.length) {
        const beside = (parsed.projectReferences ?? []).find(
          ref => ref.path.endsWith('.json') && dirname(ref.path) === join(main, folder)
        );
        if (beside && this.fileExists(beside.path)) parsed = parse(beside.path);
      }
      options = parsed.options;
    } else if (folder) {
      options = this.configOptions(parentOf(folder));
    } else {
      options = {};
    }
    this.configs.set(folder, options);
    return options;
  }

  sizeOf(path) {
    try {
      return fs.statSync(join(this.root, path)).size;
    } catch {
      return 0;
    }
  }

  read(path) {
    return readPlain(join(this.root, path))?.toString('utf8').replace(/^\uFEFF/, '');
  }

  /** Where a path is once links to this worktree's own packages are followed. */
  follow(path) {
    if (!this.unlinked.size || !path.includes('/node_modules/')) return path;
    for (const [link, target] of this.unlinked) {
      if (path === link || path.startsWith(`${link}/`)) return target + path.slice(link.length);
    }
    return path;
  }

  /** The path inside the worktree, or null for one outside it or installed. */
  own(path) {
    const { main } = this.repo;
    if (path === main) return '';
    if (!path.startsWith(`${main}/`)) return null;
    const inside = path.slice(main.length + 1);
    return /(?:^|\/)node_modules(?:\/|$)/.test(inside) ? null : inside;
  }

  fileExists(path) {
    path = this.follow(path);
    const own = this.own(path);
    return own === null ? this.repo.installed(path).isFile : this.files.has(own);
  }

  readFile(path) {
    path = this.follow(path);
    const own = this.own(path);
    if (own !== null) return this.files.has(own) ? this.read(own) : undefined;
    return this.repo.ts.sys.readFile(path);
  }

  directoryExists(path) {
    path = this.follow(path);
    const own = this.own(path);
    return own === null ? this.repo.installed(path).isFolder : this.folders.has(own);
  }

  realpath(path) {
    path = this.follow(path);
    return this.own(path) === null ? this.repo.realpath(path) : path;
  }

  host() {
    const { ts, main } = this.repo;
    return {
      getProjectVersion: () => String(this.version),
      getCompilationSettings: () => this.options,
      getScriptFileNames: () => this.roots,
      getScriptVersion: path => {
        const own = this.own(path);
        return own === null ? 'installed' : (this.files.get(own) ?? 'gone');
      },
      // Read only when the registry has no parsed copy of this version.
      getScriptSnapshot: path => {
        if (!this.fileExists(path)) return undefined;
        let text;
        const get = () => (text ??= this.readFile(path) ?? '');
        return {
          getText: (start, end) => get().slice(start, end),
          getLength: () => get().length,
          getChangeRange: () => undefined,
        };
      },
      getCurrentDirectory: () => main,
      getDefaultLibFileName: options => ts.getDefaultLibFilePath(options),
      useCaseSensitiveFileNames: () => true,
      fileExists: path => this.fileExists(path),
      readFile: path => this.readFile(path),
      directoryExists: path => this.directoryExists(path),
      realpath: path => this.realpath(path),
      getDirectories: path => {
        const own = this.own(path);
        if (own !== null) return [...(this.folders.get(own) ?? [])];
        return fs.existsSync(path) ? ts.sys.getDirectories(path) : [];
      },
      resolveModuleNameLiterals: (literals, from) =>
        literals.map(literal => this.resolveImport(literal.text, from)),
    };
  }

  resolveImport(name, from) {
    const { ts } = this.repo;
    const folder = dirname(from);
    const key = `${folder}\0${name}`;
    let found = this.resolutions.get(key);
    if (!found) {
      const own = this.own(folder);
      const theirs = own === null ? {} : this.configOptions(own);
      const { paths, pathsBasePath, baseUrl, customConditions, moduleResolution } = theirs;
      const options = {
        ...this.options,
        paths,
        pathsBasePath,
        baseUrl,
        // Conditions only mean something to resolutions that read `exports`.
        ...(moduleResolution === undefined ||
        moduleResolution >= ts.ModuleResolutionKind.Node16
          ? { customConditions }
          : {}),
      };
      found = ts.resolveModuleName(name, from, options, this.resolverHost ??= this.host());
      this.resolutions.set(key, found);
    }
    return found;
  }

  dispose() {
    this.service.dispose();
  }
}

/** One repository: its TypeScript, and what its worktrees share. */
class Repo {
  constructor(main) {
    this.main = main;
    const lib = join(main, 'node_modules/typescript/lib');
    this.ts = createRequire(import.meta.url)(join(lib, 'typescript.js'));
    if (!this.ts.createLanguageService) {
      throw new IndexError(`TypeScript ${this.ts.version} in ${main} has no language service.`);
    }
    this.views = new Map();
    this.declared = new Map();
    this.forget();
  }

  forget() {
    for (const view of this.views.values()) view.dispose();
    this.views.clear();
    this.sources = new Map();
    this.stats = new Map();
    this.realpaths = new Map();
    this.stamp = this.installStamp();
  }

  /** Changes when packages are installed. */
  installStamp() {
    return ['', '.yarn-state.yml', '.package-lock.json', '.modules.yaml']
      .map(name => fs.statSync(join(this.main, 'node_modules', name), { throwIfNoEntry: false })?.mtimeMs)
      .join();
  }

  installed(path) {
    let known = this.stats.get(path);
    if (!known) {
      let stat;
      try {
        stat = fs.statSync(path, { throwIfNoEntry: false });
      } catch {
        // A path through a file, say.
      }
      known = { isFile: !!stat?.isFile(), isFolder: !!stat?.isDirectory() };
      this.stats.set(path, known);
    }
    return known;
  }

  realpath(path) {
    if (!this.realpaths.has(path)) {
      let real = path;
      try {
        real = fs.realpathSync.native(path);
      } catch {
        // Not there in the main checkout, but maybe in the worktree.
      }
      this.realpaths.set(path, real);
    }
    return this.realpaths.get(path);
  }

  /**
   * TypeScript's own registry keeps one version of a path and edits it in
   * place; this one keeps a version per blob, so worktrees don't disturb
   * each other.
   */
  registry() {
    const { ts } = this;
    const acquire = (path, languageVersion, snapshot, version, scriptKind) => {
      const key = `${path}\0${version}`;
      let source = this.sources.get(key);
      if (!source) {
        source = ts.createLanguageServiceSourceFile(
          path, snapshot, languageVersion, version, false, scriptKind
        );
        this.sources.set(key, source);
      }
      return source;
    };
    const parseOptions = options =>
      typeof options === 'object' && 'languageVersion' in options
        ? options
        : { languageVersion: ts.ScriptTarget.ESNext };
    const plain = (path, _settings, snapshot, version, kind, options) =>
      acquire(path, parseOptions(options), snapshot, version, kind);
    const keyed = (path, _path, _settings, _key, snapshot, version, kind, options) =>
      acquire(path, parseOptions(options), snapshot, version, kind);
    return {
      acquireDocument: plain,
      updateDocument: plain,
      acquireDocumentWithKey: keyed,
      updateDocumentWithKey: keyed,
      getKeyForCompilationSettings: () => 'one',
      releaseDocument() {},
      releaseDocumentWithKey() {},
      reportStats: () => '',
    };
  }

  /** Drop parsed files that no loaded worktree uses. */
  prune() {
    const used = new Set();
    for (const view of this.views.values()) {
      for (const source of view.service.getProgram().getSourceFiles()) used.add(source);
    }
    for (const [key, source] of this.sources) if (!used.has(source)) this.sources.delete(key);
  }

  /** Unload worktrees until what is left fits, the last one with everything. */
  shrink() {
    const heapMb = () => {
      collectGarbage();
      return process.memoryUsage().heapUsed / 2 ** 20;
    };
    while (heapMb() > MAX_HEAP_MB && this.views.size) {
      const [[root, oldest]] = this.views;
      log(`over ${MAX_HEAP_MB}MB, unloading ${root}`);
      if (this.views.size === 1) return this.forget();
      oldest.dispose();
      this.views.delete(root);
      this.prune();
    }
  }

  /** The worktree at `root`, loaded and up to date. */
  async view(root) {
    if (this.stamp !== this.installStamp()) this.forget();
    const view = this.views.get(root) ?? new View(this, root);
    this.views.delete(root);
    const synced = await view.sync();
    this.views.set(root, view);
    let dropped = false;
    for (const [other, old] of this.views) {
      if (this.views.size <= MAX_VIEWS) break;
      old.dispose();
      this.views.delete(other);
      dropped = true;
    }
    return { view, synced, dropped };
  }

  /** Declarations whose path ends with `names`, in the worktree at `root`. */
  async declarations(root, names, file) {
    const files = file
      ? [file]
      : zsplit(
          await git(
            root, 'grep', '--untracked', '-IlzwF', '--all-match',
            ...names.flatMap(name => ['-e', name]),
            '--', '*.ts', '*.tsx', '*.mts', '*.cts', '*.js', '*.jsx', '*.mjs', '*.cjs'
          )
        );
    return files.flatMap(path => {
      const data = CODE.test(path) && readPlain(join(root, path));
      if (!data || (JS.test(path) && data.length > MAX_JS_BYTES)) return [];
      const key = `${path}\0${blobId(data)}`;
      if (!this.declared.has(key)) {
        if (this.declared.size > 20_000) this.declared.clear();
        this.declared.set(
          key,
          declarationsIn(this.ts, path, data.toString('utf8').replace(/^\uFEFF/, ''))
        );
      }
      return this.declared
        .get(key)
        .filter(
          d =>
            names.length <= d.path.length &&
            names.every((name, i) => name === d.path[d.path.length - names.length + i])
        );
    });
  }

  async references(root, names, file, line) {
    const all = await this.declarations(root, names, file);
    const matches = line ? all.filter(d => d.lines.includes(line)) : all;
    if (matches.length !== 1) {
      const listed = matches.length ? matches : all;
      return {
        declarations: listed.slice(0, MAX_LISTED).map(brief),
        matched: matches.length,
        total: listed.length,
      };
    }
    const [declaration] = matches;
    const { view, synced, dropped } = await this.view(root);
    const program = view.service.getProgram();
    if (synced || dropped) this.prune();
    const path = join(this.main, declaration.file);
    const source = program.getSourceFile(path);
    if (!source) throw new IndexError(`${declaration.file} was not loaded.`);
    const position = source.getPositionOfLineAndCharacter(
      declaration.line - 1, declaration.offset - 1
    );
    if (!source.text.startsWith(names.at(-1), position) && !/['"]/.test(source.text[position])) {
      throw new IndexError(`${declaration.file} changed while it was being read; ask again.`);
    }
    const groups = view.service.findReferences(path, position);
    // The declaration is always in the answer, so an empty one is a failure.
    if (!groups?.some(group => group.references.length)) {
      throw new IndexError('TypeScript answered without even the declaration itself.');
    }
    const seen = new Set();
    const references = [];
    for (const ref of groups.flatMap(group => group.references)) {
      const key = `${ref.fileName}:${ref.textSpan.start}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const at = program.getSourceFile(ref.fileName);
      const { line, character } = at.getLineAndCharacterOfPosition(ref.textSpan.start);
      const starts = at.getLineStarts();
      references.push({
        file: view.own(ref.fileName) ?? ref.fileName,
        line: line + 1,
        offset: character + 1,
        kind: ref.isDefinition ? 'declaration' : kindOfUse(this.ts, at, ref.textSpan.start),
        text: at.text.slice(starts[line], starts[line + 1]).trim().slice(0, 200),
      });
    }
    references.sort(
      (a, b) =>
        (a.file < b.file ? -1 : a.file > b.file ? 1 : 0) ||
        a.line - b.line ||
        a.offset - b.offset
    );
    return { declaration: brief(declaration), references, synced };
  }
}

const brief = d => ({
  file: d.file,
  line: d.line,
  path: d.path.join('/'),
  kind: d.kind,
  startLine: d.startLine,
  endLine: d.endLine,
});

// ------------------------------------------------------------------- daemon

const repos = new Map();
let queue = Promise.resolve();

/** One at a time, so that two questions don't load the same worktree twice. */
function inTurn(work) {
  const result = queue.then(work);
  queue = result.catch(() => {});
  return result;
}

async function locate(repoPath) {
  if (!repoPath || !isAbsolute(repoPath)) throw new IndexError('repo_path must be absolute');
  if (!fs.existsSync(repoPath)) throw new IndexError(`No such folder: ${repoPath}`);
  const out = await git(
    repoPath, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir'
  );
  const [root, home] = out.trimEnd().split('\n').map(p => fs.realpathSync(p));
  if (!repos.has(home)) {
    // The first worktree listed is the main one, where packages are installed.
    const listed = await git(root, 'worktree', 'list', '--porcelain');
    const first = fs.realpathSync(/^worktree (.*)$/m.exec(listed)[1]);
    const main = [first, root].find(dir =>
      fs.existsSync(join(dir, 'node_modules/typescript/lib/typescript.js'))
    );
    if (!main) {
      throw new IndexError(
        `Neither ${first} nor ${root} has node_modules/typescript, so the index can't read this repo (it covers TypeScript and JavaScript only). Search with rg.`
      );
    }
    // The daemon runs this code: it has to come from an install, not a commit.
    if ((await git(main, 'ls-files', 'node_modules')).trim()) {
      throw new IndexError(`node_modules is committed in ${main}; the index won't run code from it.`);
    }
    if (!repos.has(home)) repos.set(home, new Repo(main));
  }
  return { repo: repos.get(home), root };
}

function readSymbol({ symbol, file }, root) {
  const names = String(symbol ?? '').split(/[/.]/).filter(Boolean);
  if (!names.length) throw new IndexError('symbol is empty');
  if (!file) return { names };
  const [, path, line] = /^(.*?)(?::(\d+))?$/.exec(file);
  const full = resolve(root, path);
  if (!fs.existsSync(full)) throw new IndexError(`No such file: ${path}`);
  const inRepo = relative(root, fs.realpathSync(full));
  if (inRepo.startsWith('..')) throw new IndexError(`${path} is outside ${root}`);
  return { names, file: inRepo, line: line && Number(line) };
}

async function answer(request) {
  const { op } = request;
  if (op === 'ping') return {};
  if (op === 'status') {
    return {
      pid: process.pid,
      rssMb: Math.round(process.memoryUsage.rss() / 2 ** 20),
      repos: [...repos.values()].map(repo => ({
        main: repo.main,
        typescript: repo.ts.version,
        parsed: repo.sources.size,
        worktrees: [...repo.views.keys()],
      })),
    };
  }
  if (op !== 'references' && op !== 'definitions') throw new IndexError(`unknown op: ${op}`);

  const { repo, root } = await locate(request.repo_path);
  const { names, file, line } = readSymbol(request, root);
  if (op === 'definitions') {
    const all = await repo.declarations(root, names, file);
    const matches = line ? all.filter(d => d.lines.includes(line)) : all;
    const [only] = matches;
    return {
      total: matches.length,
      declarations: matches.slice(0, MAX_LISTED).map(brief),
      text:
        matches.length === 1
          ? fs
              .readFileSync(join(root, only.file), 'utf8')
              .split('\n')
              .slice(only.startLine - 1, only.endLine)
          : undefined,
    };
  }
  return inTurn(async () => {
    // One repo at a time is loaded.
    for (const other of repos.values()) if (other !== repo && other.views.size) other.forget();
    const began = Date.now();
    const result = await repo.references(root, names, file, line);
    const heapMb = Math.round(process.memoryUsage().heapUsed / 2 ** 20);
    log(`references ${names.join('/')} ${root} ${Date.now() - began}ms synced=${result.synced ?? '-'} heap=${heapMb}MB`);
    if (heapMb > MAX_HEAP_MB) repo.shrink();
    return result;
  });
}

function serve(stateDir) {
  fs.mkdirSync(stateDir, { recursive: true, mode: 0o700 });
  stateDir = fs.realpathSync(stateDir);
  const socketPath = join(stateDir, 'daemon.sock');
  let active = 0;
  let idle;
  const quit = () => {
    fs.rmSync(socketPath, { force: true });
    process.exit(0);
  };
  const rest = () => {
    clearTimeout(idle);
    if (!active) idle = setTimeout(quit, IDLE_MS);
  };
  const server = createServer({ allowHalfOpen: true }, socket => {
    let text = '';
    let taken = false;
    socket.setEncoding('utf8');
    socket.on('error', () => {});
    socket.on('data', async chunk => {
      text += chunk;
      if (taken || !text.includes('\n')) return;
      taken = true;
      active++;
      clearTimeout(idle);
      let reply;
      let stop = false;
      try {
        const request = JSON.parse(text);
        stop = request.op === 'stop';
        reply = { ok: true, ...(stop ? {} : await answer(request)) };
      } catch (error) {
        if (!(error instanceof IndexError)) log(error.stack);
        reply = { ok: false, error: error.message };
      }
      active--;
      rest();
      socket.end(`${JSON.stringify(reply)}\n`, () => stop && quit());
    });
  });
  server.on('error', error => {
    if (error.code !== 'EADDRINUSE') throw error;
    // Another daemon, or the socket of one that was killed.
    const probe = createConnection(socketPath);
    probe.on('connect', () => process.exit(0));
    probe.on('error', () => {
      fs.rmSync(socketPath, { force: true });
      server.listen(socketPath);
    });
  });
  server.on('listening', () => {
    fs.chmodSync(socketPath, 0o600);
    log('listening', process.pid);
    rest();
  });
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, quit);
  server.listen(socketPath);
}

serve(process.argv[2]);
