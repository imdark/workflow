# code-index Specification

## Purpose
`find_references` and `find_definition` are two tools on the wf-tools MCP server that answer where a TypeScript or JavaScript symbol is used and where it is declared, by type rather than by text. All agents on a machine share one background process, which loads a repository once and answers for each of its worktrees.

## Requirements

### Requirement: find_references lists the uses of one symbol

`find_references` SHALL take a `symbol`, a name or `Class/member`, and return its declaration, the number of references and files, and each reference as its file, line, kind and line of code. Kinds include `call`, `import` and `declaration`. It SHALL leave out uses of other symbols with the same name. It SHALL list at most 200 references and say how many more there are.

#### Scenario: two classes have a method of the same name

- **WHEN** `Docs/open` is asked for and `Tabs` also has an `open` that is called
- **THEN** only the calls to the one in `Docs` are listed

#### Scenario: the use is in another package

- **WHEN** the caller imports the symbol through a workspace package or a path alias in its own `tsconfig.json`
- **THEN** the call is listed

### Requirement: An ambiguous name lists the declarations instead

When a name matches more than one declaration, `find_references` SHALL look nothing up and SHALL list up to 40 of the declarations. `file`, as `path` or `path:line`, SHALL narrow the match.

#### Scenario: a line picks one

- **WHEN** `open` is asked for with `file` set to the path and line of one declaration
- **THEN** the references to that one are listed

### Requirement: find_definition shows where a symbol is declared

`find_definition` SHALL list the declarations of a symbol, up to 40, and SHALL add the source, up to 80 lines, when there is exactly one.

#### Scenario: one declaration

- **WHEN** a name with one declaration is asked for
- **THEN** its file, line and source are returned

### Requirement: Answers come from the asking worktree as it is now

Each answer SHALL be computed from the files of the worktree that `repo_path` is in (the current folder by default), with uncommitted edits, untracked files that git does not ignore, and deletions counted. Files of another worktree SHALL NOT be counted.

#### Scenario: a file is added in one worktree

- **WHEN** a worktree gains an uncommitted file that calls the symbol
- **THEN** the call is listed for that worktree and not for the main checkout

### Requirement: The checkouts are only read

The index SHALL NOT write to a worktree, and SHALL work in a worktree that has no `node_modules`, using the packages installed in the main checkout.

#### Scenario: a worktree with nothing installed

- **WHEN** references are asked for in a worktree without `node_modules`
- **THEN** they are answered, and `git status` there stays empty

### Requirement: One process serves every agent

The first question SHALL start the background process, and later ones from any agent SHALL use it. Its socket SHALL be readable and writable by its user only. It SHALL quit after 20 minutes without a question.

#### Scenario: agents ask at the same time

- **WHEN** six questions arrive with no process running
- **THEN** one process starts and answers all six

#### Scenario: the process was killed

- **WHEN** a question is asked after that
- **THEN** a new process starts and answers it

### Requirement: Memory is bounded by unloading worktrees

The process SHALL keep at most 3 worktrees loaded. When its heap is over 4500 MB after an answer it SHALL unload worktrees, the one asked about longest ago first, until it is under.

#### Scenario: over the limit

- **WHEN** the heap is over the limit after an answer
- **THEN** worktrees are unloaded, and the next question about one is still answered

### Requirement: Only an installed TypeScript is run

The index SHALL use the TypeScript in the repository's `node_modules`. It SHALL refuse when `node_modules` has files committed to git, and when no TypeScript is installed it SHALL say to search with rg.

#### Scenario: node_modules is committed

- **WHEN** git tracks a file under `node_modules`
- **THEN** the answer is an error and nothing from there is run

### Requirement: A question that cannot be answered in time says so

A tool call SHALL wait at most 100 seconds. After that, and for the other failures it expects, it SHALL answer with a line starting `Error:`.

#### Scenario: the repository is still loading

- **WHEN** 100 seconds pass without an answer
- **THEN** the answer says to ask again shortly or use rg
