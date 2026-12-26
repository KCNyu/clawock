// CLI 0.28.3 reads the config more than once and has no token environment
// option. Supply only that virtual path in memory, without running login.
import fs from 'node:fs/promises'
import { syncBuiltinESMExports } from 'node:module'

const readFile = fs.readFile
const config = JSON.stringify({ registry: 'https://clawhub.ai', token: process.env.CLAWHUB_TOKEN })
delete process.env.CLAWHUB_TOKEN
process.env.CLAWHUB_CONFIG_PATH = '/dev/null/clawhub.json'
fs.readFile = async (path, ...args) =>
  path === process.env.CLAWHUB_CONFIG_PATH ? config : readFile(path, ...args)
syncBuiltinESMExports()
