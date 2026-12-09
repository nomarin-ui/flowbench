// Starts Vitest (`npm test`) from a path whose drive letter is upper case.
//
// Windows: when the terminal's folder is spelled `c:\...` (lower case, as some VS Code
// terminals and tools do), npm starts the Vitest CLI from `file:///c:/...` while the test
// workers load Vitest from `file:///C:/...`. Node treats those as two different modules, so
// every test file fails with "Vitest failed to find the runner / current suite".
import { fileURLToPath, pathToFileURL } from 'node:url'

const cli = fileURLToPath(new URL('./node_modules/vitest/vitest.mjs', import.meta.url))
await import(pathToFileURL(cli.replace(/^[a-z]:/, (drive) => drive.toUpperCase())).href)
