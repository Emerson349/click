import { Plugin } from "@opencode/plugin"
import { spawnSync } from "node:child_process"
import path from "node:path"

const ALLOWED_FILE = "src/click/core.py"

const isBypass = (cmd: string) =>
  /\bgit\b.*\bcommit\b.*(?:--no-verify\b|\s-[a-zA-Z]*n\b)/i.test(cmd) ||
  /\bcore\.hooksPath\b|\bGIT_CONFIG_(?:PARAMETERS|COUNT)\b/i.test(cmd)

const isGitCommit = (cmd: string) =>
  /\bgit(?:\.exe)?\s+(?:-\S+\s+)*commit\b/i.test(cmd)

const isAllowedFile = (raw: string, root: string) => {
  const rel = path.isAbsolute(raw) ? path.relative(root, raw) : raw
  return rel.replaceAll("\\", "/").replace(/^\.\//, "").toLowerCase() === ALLOWED_FILE
}

export default Plugin.define({
  id: "click.refactoring-sensor",
  async setup(ctx) {
    const root = ctx.location.directory

    await ctx.permission.hook("evaluate", (event) => {
      if (event.action === "edit") {
        const forbidden = event.resources.find((r) => !isAllowedFile(r, root))
        if (forbidden) {
          event.effect = "deny"
          event.message = `Edicao bloqueada em \`${forbidden}\`. Apenas \`${ALLOWED_FILE}\` pode ser alterado.`
        }
        return
      }

      if (event.action !== "shell") return

      for (const cmd of event.resources) {
        if (isBypass(cmd)) {
          event.effect = "deny"
          event.message = "Bloqueado: tentativa de contornar o hook do Git (--no-verify / core.hooksPath)."
          return
        }

        if (isGitCommit(cmd)) {
          const res = spawnSync("uv", ["run", "--no-sync", "python", "scripts/sensor.py"], {
            cwd: root,
            encoding: "utf-8",
          })
          if (res.status !== 0) {
            const output = `${res.stdout ?? ""}\n${res.stderr ?? ""}`.trim()
            event.effect = "deny"
            event.message = `Commit bloqueado pelo sensor (exit ${res.status ?? 1}). Corrija e tente novamente:\n\n${output}`
            return
          }
        }
      }
    })
  },
})