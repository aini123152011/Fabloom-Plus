/** 构建与 npm 版本严格对应的 Python 发行包和带哈希的运行依赖清单。 */
import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../../', import.meta.url));
const output = join(root, 'packages', 'cli', 'runtime');
const metadata = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
const version = metadata.version.replace('-rc.', 'rc');
const wheel = `fabloom_plus-${version}-py3-none-any.whl`;
mkdirSync(output, { recursive: true });
const options = { cwd: root, stdio: 'inherit' };
// uv 会在构建目录写入忽略规则。发布目录只放显式列出的运行文件。
const projectVersion = execFileSync('uv', ['version', '--short'], { cwd: root, encoding: 'utf8' });
if (projectVersion.trim() !== version || !metadata.files.includes(`runtime/${wheel}`)) {
  throw new Error(`请核对 npm 和 Python 版本，需要 ${wheel}。`);
}
execFileSync('uv', ['build', '--wheel'], options);
copyFileSync(join(root, 'dist', wheel), join(output, wheel));
execFileSync('uv', [
  'export', '--locked', '--no-dev', '--no-emit-project', '--no-header', '--no-annotate',
  '--quiet', '--output-file', join(output, 'requirements.txt'),
], options);
