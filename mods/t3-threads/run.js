// Run the Python files of this folder on the machine that has T3 Code.
import { appHome, exec, readTextFile } from "herdr";
import { partsOf } from "./model.js";

export const MOD = "mods/t3-threads";
export const file = name => readTextFile(`${appHome()}/${MOD}/${name}`);

// Each file is a module for the files after it. The last one is the program. Python 3 of each age must know this text.
const LOAD = `import json, sys, types
if sys.version_info < (3, 9):
    sys.exit("Python %d.%d is too old" % sys.version_info[:2])
given = json.loads("".join(sys.argv[1:]))
for name, source in given["sources"]:
    module = sys.modules[name[:-3]] = types.ModuleType(name[:-3])
    exec(compile(source, name, "exec"), module.__dict__)
`;
export const READ = `${LOAD}sys.exit(module.main(json.dumps(given["input"])))`;
const SET_UP = `${LOAD}sys.exit(module.main(given["input"], given["sources"]))`;

// Start Python with the arguments of this script. On a Mac without the developer tools, /usr/bin/python3 opens a window
// that asks to install them, and the panel looks often. Thus never start that one. `xcode-select -p` only prints a path.
const PYTHON = String.raw`if [ "$(uname)" = Darwin ]; then
  tools=$(xcode-select -p 2>/dev/null)
  IFS=:
  for folder in $PATH /opt/homebrew/bin /usr/local/bin $tools/usr/bin; do
    [ ! -x "$folder/python3" ] || [ "$folder/python3" -ef /usr/bin/python3 ] || exec "$folder/python3" "$@"
  done
  echo "This Mac has no Python 3." >&2
  exit 127
fi
exec python3 "$@"`;

/** Run a program with these files, and give what it printed. The sources go there as an argument, so the machine
 *  needs no copy. `-I` keeps the folders of that machine out of the program. */
export async function python(program, names, input, machine, timeout) {
  const sources = await Promise.all(names.map(async name => [name, await file(name)]));
  const missing = sources.find(([, source]) => source === null);
  if (missing) throw { stderr: `The mod has no file ${missing[0]}. Copy its full folder again.` };
  const result = await exec("sh", ["-c", PYTHON, "sh", "-I", "-c", program, ...partsOf({ sources, input })], { on: machine, timeout })
    .catch(error => { throw { error: String(error?.message ?? error) }; });
  if (result.code !== 0) throw result;
  return result.stdout;
}

/** Let install.py do one step on a machine. A failure of the step is an answer too. */
export async function setUp(input, machine) {
  const program = JSON.parse(await file("program.json") ?? "null");
  if (!program) throw { stderr: "The mod has no file program.json. Copy its full folder again." };
  const said = await python(SET_UP, Object.keys(program.files), { ...input, program }, machine, input.do === "look" ? 20000 : 300000);
  let answer;
  try { answer = JSON.parse(said.trim().split("\n").pop()); } catch {}
  if (!["ok", "failed"].includes(answer?.state)) throw { stderr: "The answer of python3 is not complete." };
  return answer;
}
