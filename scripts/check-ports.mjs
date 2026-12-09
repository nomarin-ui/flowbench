// Before starting the dev servers: fail with a clear message if a port is already taken,
// instead of a second server starting next to an old one (on Windows both can listen).
// Usage: node scripts/check-ports.mjs 5173 8000
import net from 'node:net'

function answers(port, host) {
  return new Promise((done) => {
    const socket = net.connect({ port, host })
    const finish = (inUse) => {
      socket.destroy()
      done(inUse)
    }
    socket.once('connect', () => finish(true))
    socket.once('error', () => finish(false))
    socket.setTimeout(1000, () => finish(false))
  })
}

const busy = []
for (const port of process.argv.slice(2).map(Number)) {
  if ((await answers(port, '127.0.0.1')) || (await answers(port, '::1'))) busy.push(port)
}
for (const port of busy) {
  console.error(
    `Port ${port} is in use, probably an old \`npm run dev\`. Run \`npm run stop\` first.`,
  )
}
process.exit(busy.length > 0 ? 1 : 0)
