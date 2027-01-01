import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { session } from '../src/api/session'

// jsdom draws nothing, so it leaves out modal dialogs.
HTMLDialogElement.prototype.showModal = function () {
  this.open = true
}

afterEach(() => {
  cleanup()
  session.clear()
  vi.unstubAllGlobals()
})
