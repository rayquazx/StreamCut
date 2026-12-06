#!/usr/bin/env node
// Generates THIRD_PARTY_NOTICES.md: every third-party component shipped in the installer with its
// licence and the full licence/notice texts the licences require.
//
//   node scripts/notices.mjs [--python <python of the bundled runtime>] [--output <notice file>]
//
// npm: packages reachable from app/package.json "dependencies" in package-lock.json (they end up in
// the renderer bundle). Python: the closure of engine/pyproject.toml dependencies, read from the
// given interpreter with importlib.metadata (default: engine/.venv). Manual sections: ffmpeg,
// Python runtime, Electron/Chromium, fonts, models, JASSUB's native libraries.
import { execFileSync } from 'node:child_process'
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const argv = process.argv.slice(2)
const pyArg = argv.includes('--python') ? argv[argv.indexOf('--python') + 1] : null
const python = pyArg ?? join(root, 'engine', '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const output = argv.includes('--output') ? resolve(argv[argv.indexOf('--output') + 1]) : join(root, 'THIRD_PARTY_NOTICES.md')

// --- npm ---------------------------------------------------------------------------------
const lock = JSON.parse(readFileSync(join(root, 'package-lock.json'), 'utf8')).packages
const appPkg = JSON.parse(readFileSync(join(root, 'app', 'package.json'), 'utf8'))
const seen = new Map()
function resolvePkg(name, from) {
  for (let dir = from; ; dir = dir.includes('node_modules') ? dir.slice(0, dir.lastIndexOf('/node_modules')) : '') {
    const key = `${dir ? dir + '/' : ''}node_modules/${name}`
    if (lock[key]) return key
    if (!dir) return null
  }
}
function walk(name, from) {
  const key = resolvePkg(name, from)
  if (!key || seen.has(key)) return
  const meta = lock[key]
  if (meta.link) return // workspace package (@streamcut/shared): our own code
  seen.set(key, meta)
  for (const dep of Object.keys({ ...meta.dependencies, ...meta.optionalDependencies })) walk(dep, key)
}
for (const dep of Object.keys(appPkg.dependencies ?? {})) walk(dep, 'app')
// replaced by an empty module in electron.vite.config.ts (GPL-3.0, not needed in Chromium): not shipped
const NOT_BUNDLED = new Set(['rvfc-polyfill'])
for (const k of [...seen.keys()]) if (NOT_BUNDLED.has(k.split('node_modules/').pop())) seen.delete(k)

function licenseText(dir) {
  if (!existsSync(dir)) return null
  const file = readdirSync(dir).find((f) => /^(licen[cs]e|copying|notice)(\.md|\.txt)?$/i.test(f))
  return file ? readFileSync(join(dir, file), 'utf8').trim() : null
}
const npm = [...seen.entries()]
  .map(([key, meta]) => ({ name: key.split('node_modules/').pop(), version: meta.version, license: meta.license ?? 'see text', text: licenseText(join(root, key)) }))
  .sort((a, b) => a.name.localeCompare(b.name))

// --- Python ------------------------------------------------------------------------------
const pyCode = String.raw`
import json, re, tomllib
from importlib import metadata
from pathlib import Path
deps = tomllib.loads(Path("engine/pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
name_of = lambda req: re.split(r"[ ;<>=!~\[]", req.strip(), 1)[0].lower().replace("_", "-")
todo, out = [name_of(d) for d in deps], {}
while todo:
    n = todo.pop()
    if n in out:
        continue
    try:
        d = metadata.distribution(n)
    except metadata.PackageNotFoundError:
        continue
    m = d.metadata
    lic = m.get("License-Expression") or ""
    if not lic or len(lic) > 80:
        cls = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
        lic = ", ".join(cls) or (m.get("License") or "")[:80] or "see text"
    texts = []
    for f in d.files or []:
        if re.search(r"(LICEN[CS]E|COPYING|NOTICE)", f.name, re.I) and "dist-info" in str(f) or re.search(r"licenses?/", str(f)):
            try:
                texts.append(Path(d.locate_file(f)).read_text(encoding="utf-8", errors="replace").strip())
            except OSError:
                pass
    out[n] = {"name": m["Name"], "version": d.version, "license": lic, "text": "\n\n".join(texts[:3])}
    for r in d.requires or []:
        if "extra ==" not in r or 'extra == "default"' in r:
            todo.append(name_of(r))
print(json.dumps(sorted(out.values(), key=lambda x: x["name"].lower())))
`
const py = JSON.parse(execFileSync(python, ['-c', pyCode], { cwd: root, maxBuffer: 64 * 2 ** 20 }).toString())

// --- fonts ---------------------------------------------------------------------------------
const fontCode = String.raw`
import json, struct
from pathlib import Path
out = []
for f in sorted(Path("engine/assets/fonts").glob("*.ttf")):
    d = f.read_bytes(); n = struct.unpack(">H", d[4:6])[0]; names = {}
    for i in range(n):
        tag, _, off, _ = struct.unpack(">4sIII", d[12+16*i:28+16*i])
        if tag == b"name":
            _, cnt, so = struct.unpack(">HHH", d[off:off+6])
            for j in range(cnt):
                pid, _, _, nid, l, o = struct.unpack(">6H", d[off+6+12*j:off+18+12*j])
                if pid == 3 and nid in (0, 4):
                    names[nid] = d[off+so+o:off+so+o+l].decode("utf-16-be", "replace")
    out.append({"file": f.name, "name": names.get(4, f.stem), "copyright": names.get(0, "")})
print(json.dumps(out))
`
const fonts = JSON.parse(execFileSync(python, ['-c', fontCode], { cwd: root }).toString())

// --- document ------------------------------------------------------------------------------
const L = []
L.push('# Third-party notices', '')
L.push('StreamCut ships the components below. Each keeps its own licence; the full texts follow each list.', '')
L.push('StreamCut does not contain code copied from other applications. ViralCut (github.com/vanwild11/viralcut) was used only as a reference for ideas (UX, CPU limits, GPU choice); MoneyPrinterTurbo is not used — a search of the source tree finds no code from either project.', '')
L.push('## FFmpeg (GPL-3.0-or-later build)', '')
L.push('The installer contains separate FFmpeg and FFprobe executables, including libx264 and libx265. See the bundled build metadata for the exact configuration.', '')
L.push('- Licence text: `ffmpeg/LICENSE.txt` next to the binaries in the installed app and `licenses/GPL-3.0.txt` in this repository.')
L.push('- Exact build: `ffmpeg/SOURCE.txt` and `ffmpeg/BUILDCONF.txt` in the installed app.')
L.push('- Source: see the upstream source reference in `ffmpeg/SOURCE.txt` for the packaged binaries.', '')
L.push('## Python runtime', '')
L.push('The `av` (PyAV) wheel used by faster-whisper carries its own FFmpeg shared libraries built under the LGPL-2.1 (see its licence text below).', '')
L.push('The standard build uses CPython 3.11 from python-build-standalone (https://github.com/astral-sh/python-build-standalone, MPL-2.0 build scripts). Local Windows builds can stage an existing CPython 3.11 installation. CPython is under the PSF License. See the license files in the bundled Python runtime for its libraries and their terms.', '')
L.push('## Microsoft Visual C++ runtime (Windows)', '')
L.push('The Windows build ships the unmodified Visual C++ 2015–2022 runtime DLLs (msvcp140.dll, msvcp140_1.dll, concrt140.dll, vcomp140.dll and related files) next to the bundled python.exe, taken from the `msvc-runtime` wheel. They are "Distributable Code" under the Microsoft Software License Terms for Visual Studio (https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution); the REDIST list is in `python/Lib/site-packages/msvc_runtime-*.dist-info/licenses/LICENSE`.', '')
L.push('## Electron and Chromium', '')
L.push('Electron (MIT) with Chromium (BSD-style and others). Their full notices are installed as `LICENSE.electron.txt` and `LICENSES.chromium.html` next to the StreamCut executable.', '')
L.push('## Models', '')
L.push('| Model | Source | Licence |', '|---|---|---|')
L.push('| Whisper small / medium (CTranslate2) | OpenAI Whisper, converted by Systran (huggingface.co/Systran/faster-whisper-small) | MIT |')
L.push('| distilbert-base-multilingual-cased-sentiments-student (ONNX) | lxyuan, ONNX by Xenova (huggingface.co/Xenova/…) | Apache-2.0 |')
L.push('| YAMNet (ONNX) | Qualcomm AI Hub port (huggingface.co/qualcomm/YamNet), original YAMNet by Google | MIT (port), Apache-2.0 (original) |')
L.push('| YuNet face detector | OpenCV Zoo, Shiqi Yu (github.com/opencv/opencv_zoo) | MIT |', '')
L.push('## Fonts (SIL Open Font License 1.1)', '')
for (const f of fonts) L.push(`- **${f.name}** (\`${f.file}\`) — ${f.copyright || 'see OFL'}`)
L.push('', 'Licence text: `licenses/OFL-1.1.txt` (and `engine/assets/fonts/OFL.txt`).', '')
L.push('## Emoji graphics (CC BY 4.0)', '')
L.push('Emoji over subtitles use a subset of **Twemoji** 15.1.0 (72×72 PNG, unmodified): Copyright 2019 Twitter, Inc and other contributors; 2024 jdecked and other contributors (https://github.com/jdecked/twemoji). Licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/); attribution and licence text in `engine/assets/emoji/LICENSE.txt`.', '')
L.push('## JASSUB native libraries (inside its WebAssembly)', '')
L.push('JASSUB (MIT wrapper) compiles libass (ISC), FreeType (FTL), HarfBuzz (MIT), FriBidi (LGPL-2.1), Fontconfig (MIT), Expat (MIT) and Brotli (MIT) to WebAssembly. FriBidi is LGPL-2.1: its source is at https://github.com/fribidi/fribidi and the WebAssembly file can be replaced by a rebuilt one (`jassub-worker*.wasm` in the app resources); text in `licenses/LGPL-2.1.txt`.', '')
L.push(`## npm packages in the app bundle (${npm.length})`, '', '| Package | Version | Licence |', '|---|---|---|')
for (const p of npm) L.push(`| ${p.name} | ${p.version} | ${p.license} |`)
L.push('', `## Python packages in the engine runtime (${py.length})`, '', '| Package | Version | Licence |', '|---|---|---|')
for (const p of py) L.push(`| ${p.name} | ${p.version} | ${p.license.replace(/\|/g, '/')} |`)
L.push('', '## Licence texts', '')
const texts = new Map()
for (const p of [...npm, ...py]) {
  if (!p.text) continue
  const k = p.text.replace(/\s+/g, ' ')
  if (!texts.has(k)) texts.set(k, { text: p.text, names: [] })
  texts.get(k).names.push(`${p.name} ${p.version}`)
}
for (const { text, names } of texts.values()) {
  L.push(`### ${names.join(', ')}`, '', '```text', text.replace(/```/g, "'''"), '```', '')
}
writeFileSync(output, L.join('\n'))
console.log(`THIRD_PARTY_NOTICES.md: ${npm.length} npm, ${py.length} python packages, ${fonts.length} fonts, ${texts.size} licence texts`)
