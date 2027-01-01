import { expect, mock, test } from 'claude-code/testing'

type Status = 'busy' | 'idle'

// Stands for the engine beneath the mod: its state, and the prompts it was handed.
function engine(on: any, first: Status, submit: () => unknown = () => undefined) {
  const world = { status: first, prompts: [] as any[], commands: [] as any[], toasts: [] as string[], line: undefined as string | undefined }
  on('session.info', () => ({ value: { transcriptPath: '', state: { status: world.status } } }))
  on('session.state', (_: unknown, e: any) => ({ status: e.status }))
  on('turn.complete', (_: unknown, e: any) => ({ text: e.answer }))
  on('ui.status', (_: unknown, e: any) => {
    world.line = e.text
    return { value: undefined }
  })
  on('ui.toast', (_: unknown, e: any) => {
    world.toasts.push(e.text)
    return { value: undefined }
  })
  on('command.run', (_: unknown, e: any) => {
    world.commands.push([e.command, e.args])
    return { text: '' }
  })
  on('prompt.submit', (_: unknown, e: any) => {
    world.prompts.push(e.text)
    return submit() ?? { text: e.text }
  })
  return world
}

const run = async ($: any, args = '') => (await $.command.run({ command: 'queue', args })).text as string

const endTurn = async ($: any, reason = 'answer', agentId?: string) => {
  await $.turn.complete({ answer: '', durationMs: 1, isAborted: reason === 'aborted', turnId: 't', reason, agentId })
  if (agentId === undefined) await $.session.state({ status: 'idle' })
}

test('/queue registers as an immediate command', async ($, on) => {
  engine(on, 'idle')
  const registered: unknown[] = []
  on('command.register', (_, spec) => {
    registered.push(spec)
    return { value: { command: 'queue' } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })

  expect(registered).toEqual([expect.objectContaining({ name: 'queue', immediate: true })])
})

test('tasks queued mid-turn wait, then start one per idle in order', async ($, on) => {
  const world = engine(on, 'busy')

  expect(await run($, 'first')).toBe('Queued as 1: first')
  expect(await run($, 'clear the cache folder')).toBe('Queued as 2: clear the cache folder')
  expect(world.prompts).toEqual([])
  expect(await run($)).toBe('1. first\n2. clear the cache folder')

  await endTurn($)
  expect(world.prompts).toEqual(['first'])
  await endTurn($)
  expect(world.prompts).toEqual(['first', 'clear the cache folder'])
  await endTurn($)
  expect(world.prompts).toHaveLength(2)
})

test('with nothing running a task starts at once', async ($, on) => {
  const world = engine(on, 'idle')
  const clock = mock.clock(on)

  expect(await run($, 'now')).toBe('Starting: now')
  await clock.advance(0)
  expect(world.prompts).toEqual(['now'])
})

test('a subagent finishing starts nothing', async ($, on) => {
  const world = engine(on, 'busy')
  await run($, 'later')
  await endTurn($, 'answer', 'agent-1')
  expect(world.prompts).toEqual([])
})

for (const reason of ['aborted', 'error']) {
  test(`a turn that ends ${reason} pauses the queue until /queue next`, async ($, on) => {
    const world = engine(on, 'busy')
    const clock = mock.clock(on)
    await run($, 'later')
    await endTurn($, reason)
    expect(world.prompts).toEqual([])

    world.status = 'idle'
    expect(await run($, 'next')).toBe('Starting: later')
    await clock.advance(0)
    expect(world.prompts).toEqual(['later'])
  })
}

test('rm and clear take tasks out', async ($, on) => {
  engine(on, 'busy')
  for (const task of ['a', 'b', 'c']) await run($, task)

  expect(await run($, 'rm 2')).toBe('Removed: b')
  expect(await run($, 'rm 9')).toBe('There is no task 9 in the queue.')
  expect(await run($)).toBe('1. a\n2. c')
  expect(await run($, 'clear')).toBe('Removed 2 queued tasks.')
  expect(await run($)).toContain('The queue is empty.')
})

test('a prompt another hook drops goes back to the front, paused', async ($, on) => {
  const world = engine(on, 'busy', () => ({ drop: 'no' }))
  const clock = mock.clock(on)
  await run($, 'a')
  await run($, 'b')
  await endTurn($)
  await clock.settle()

  expect(await run($)).toBe('1. a\n2. b')
  expect(world.line).toContain('paused')
  expect(world.toasts[0]).toContain('Could not start "a": no')
})

test('a queued slash command runs as a command, and the queue goes on after it', async ($, on) => {
  const world = engine(on, 'busy')
  const clock = mock.clock(on)
  await run($, '/plan a command-line Gale')
  await run($, '/tmp/x.log has an error')

  await endTurn($)
  await clock.settle()
  expect(world.commands).toEqual([['plan', 'a command-line Gale']])
  expect(world.prompts).toEqual([])

  await endTurn($)
  await clock.settle()
  expect(world.prompts).toEqual(['Task: /tmp/x.log has an error'])
  expect(await run($)).toContain('The queue is empty.')
})
