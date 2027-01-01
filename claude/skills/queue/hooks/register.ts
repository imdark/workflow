import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

// /queue <task> keeps a list beside the conversation. `immediate` lets it run
// while a turn streams, and nothing reaches the model until the task's own turn.
//
// The list is ours rather than Claude Code's prompt queue so that it can be
// shown and edited, and because prompts typed mid-turn can be folded into the
// running turn. One task is handed over each time the session goes idle.
const tasks = atom({ plugin: 'queue', key: 'tasks' } as const, [])
const isPaused = atom({ plugin: 'queue', key: 'isPaused' } as const, false)

const HELP = '/queue <task> adds one · /queue lists · /queue rm <n> · /queue clear · /queue next starts the first now'

const numbered = (list: readonly string[]) => list.map((task, i) => `${i + 1}. ${task}`).join('\n')

async function showStatus($: EngineInterface) {
  const count = (await read($, tasks)).length
  const paused = (await read($, isPaused)) ? ' (paused, /queue next to go on)' : ''
  $.ui.status(count ? `${count} queued${paused}` : undefined)
}

async function setPaused($: EngineInterface, value: boolean) {
  await update($, isPaused, () => value, { lasts: 'transcript' })
}

// Removes the task at `index` and returns it. `update` may run its callback
// again when another write wins, so `taken` is assigned afresh each time.
async function take($: EngineInterface, index: number): Promise<string | undefined> {
  let taken: string | undefined
  await update($, tasks, list => {
    taken = list[index]
    return list.filter((_, i) => i !== index)
  }, { lasts: 'transcript' })
  return taken
}

// Starts a task as if it had been typed. `prompt.submit` refuses any text that
// begins with a slash: a command has a call of its own, and a task that begins
// with a path gets a word in front. Resolves to why it did not start, if so.
async function start($: EngineInterface, task: string): Promise<string | undefined> {
  const command = /^\/([\w:-]+)(?:\s+([\s\S]*))?$/.exec(task)
  if (command) {
    await $.command.run({ command: command[1]!, args: command[2] ?? '' })
    return undefined
  }
  const text = task.startsWith('/') ? `Task: ${task}` : task
  return (await $.prompt.submit({ text, asUser: true })).drop
}

// Hands over a task already taken off the list; one that is refused goes back
// to the front, and the queue pauses so it isn't tried again on every idle.
async function submit($: EngineInterface, task: string) {
  await showStatus($)
  const refusal = await start($, task).catch(error => String(error))
  if (refusal !== undefined) {
    await update($, tasks, list => [task, ...list], { lasts: 'transcript' })
    await setPaused($, true)
    await showStatus($)
    $.ui.toast(`Could not start "${task}": ${refusal}. /queue rm 1 takes it out.`)
  }
}

// The terminal counts a command as busy while it runs, so there an idle prompt
// reads busy here and the task starts from the `session.state` that follows.
async function isIdle($: EngineInterface) {
  return (await $.session.info()).state?.status === 'idle'
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'queue',
      description: 'Queue a task to start when the current one is done (no task: show the queue)',
      argumentHint: '[task | rm <n> | clear | next]',
      immediate: true,
    })
    await showStatus($)

    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    if (e.agentId === undefined) {
      await setPaused($, e.reason !== 'answer')
      await showStatus($)
    }

    return next(e)
  })

  on('session.state', async ($, e, next) => {
    if (e.status === 'idle' && !(await read($, isPaused))) {
      const task = await take($, 0)
      // Not awaited: it resolves only once the task's turn starts.
      if (task !== undefined) void submit($, task)
    }

    return next(e)
  })

  on('command.run', { command: 'queue' }, async ($, e) => {
    const say = (text: string) => ({ text, isTextDisplayOnly: true as const })
    const args = e.args.trim()

    if (args === '' || args === 'list') {
      const list = await read($, tasks)
      return say(list.length ? numbered(list) : `The queue is empty.\n${HELP}`)
    }

    if (args === 'clear') {
      const count = (await read($, tasks)).length
      await update($, tasks, () => [], { lasts: 'transcript' })
      await showStatus($)
      return say(`Removed ${count} queued ${count === 1 ? 'task' : 'tasks'}.`)
    }

    const rm = /^rm\s+(\d+)$/.exec(args)
    if (rm) {
      const removed = await take($, Number(rm[1]) - 1)
      await showStatus($)
      return say(removed === undefined ? `There is no task ${rm[1]} in the queue.` : `Removed: ${removed}`)
    }

    if (args !== 'next') await update($, tasks, list => [...list, args], { lasts: 'transcript' })

    if (await isIdle($)) {
      await setPaused($, false)
      const task = await take($, 0)
      if (task === undefined) return say('The queue is empty.')
      // After this hook returns: a submit made inside it would wait on itself.
      $.clock.after(0, () => submit($, task))
      return say(`Starting: ${task}`)
    }

    await showStatus($)
    const list = await read($, tasks)
    if (args === 'next') {
      await setPaused($, false)
      await showStatus($)
      return say(list.length ? 'The first task starts as soon as nothing is running.' : 'The queue is empty.')
    }
    const paused = (await read($, isPaused)) ? '\nThe queue is paused: /queue next to go on.' : ''
    return say(`Queued as ${list.length}: ${args}${paused}`)
  })
}
