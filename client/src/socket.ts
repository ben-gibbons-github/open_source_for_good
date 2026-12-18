import { io } from 'socket.io-client'

const configuredServerUrl = import.meta.env.VITE_SERVER_URL?.trim()
const serverUrl = configuredServerUrl || (import.meta.env.DEV ? 'http://localhost:4200' : undefined)

export const socket = io(serverUrl)

/** Prefix for the server's HTTP routes (empty when the client is served by the server itself). */
export const serverBaseUrl = serverUrl ?? ''
