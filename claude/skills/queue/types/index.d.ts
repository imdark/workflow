export type QueuedTask = string

declare module 'claude-code' {
  interface PluginState {
    queue: {
      tasks: QueuedTask[]
      // Set when a turn was interrupted or failed: nothing starts by itself until a turn succeeds.
      isPaused: boolean
    }
  }
}
