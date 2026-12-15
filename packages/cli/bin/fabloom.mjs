#!/usr/bin/env node
/** 为同一用户复用按发行内容隔离的运行环境，所有工作区操作交给 Python 核心。 */
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync, unlinkSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const windows = process.platform === 'win32';
const runtime = fileURLToPath(new URL('../runtime/', import.meta.url));
const metadata = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
const version = metadata.version.replace('-rc.', 'rc');
const wheel = join(runtime, `fabloom_plus-${version}-py3-none-any.whl`);
const requirements = join(runtime, 'requirements.txt');
const data = process.env.FABLOOM_DATA_DIR || (windows ? (process.env.LOCALAPPDATA || homedir())
  : (process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share')));

/**
 * 执行安装步骤，保留标准输出给 CLI 的 JSON 和 MCP 协议。
 *
 * Args:
 *     command: 可执行文件路径。
 *     args: 按原始边界传入的参数，兼容中文及空格路径。
 */
function install(command, args) {
  const result = spawnSync(command, args, { stdio: ['ignore', 2, 2], windowsHide: true });
  if (result.error || result.status !== 0) {
    throw new Error(`运行环境安装失败，${result.error?.message || command}`);
  }
}

/**
 * 串行化同一版本的首次安装，等待其他进程完成并回收已退出进程的锁。
 *
 * Args:
 *     lock: 当前版本的独占锁路径。
 * Raises:
 *     Error: 文件系统出错或等待超过两分钟。
 */
function acquire(lock) {
  const deadline = Date.now() + 120000;
  const signal = new Int32Array(new SharedArrayBuffer(4));
  while (Date.now() < deadline) {
    try {
      writeFileSync(lock, String(process.pid), { flag: 'wx' });
      return;
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
    }
    try {
      const owner = Number(readFileSync(lock, 'utf8'));
      if (owner > 0) {
        process.kill(owner, 0);
      } else if (Date.now() - statSync(lock).mtimeMs > 30000) {
        unlinkSync(lock);
      }
    } catch (error) {
      if (error.code === 'ESRCH') {
        try {
          unlinkSync(lock);
        } catch (removeError) {
          if (removeError.code !== 'ENOENT') throw removeError;
        }
      } else if (!['ENOENT', 'EPERM'].includes(error.code)) {
        throw error;
      }
    }
    Atomics.wait(signal, 0, 0, 200);
  }
  throw new Error(`等待运行环境安装超时，请核对安装锁 ${lock}`);
}

/**
 * 首次启动时安装锁定的依赖和内置 wheel，完成校验后发布就绪标记。
 *
 * Returns:
 *     持久化的 Python 路径，独立于 npm 临时目录和产品工程。
 */
function ensureRuntime() {
  const hash = createHash('sha256').update(readFileSync(wheel))
    .update(readFileSync(requirements)).digest('hex').slice(0, 16);
  const directory = join(data, 'Fabloom', 'runtimes', `${version}-${hash}`);
  const python = windows ? join(directory, 'Scripts', 'python.exe') : join(directory, 'bin', 'python');
  const ready = join(directory, '.ready');
  if (existsSync(ready) && existsSync(python)) return python;
  mkdirSync(directory, { recursive: true });
  const lock = join(directory, '.installing');
  acquire(lock);
  try {
    if (existsSync(ready) && existsSync(python)) return python;
    if (existsSync(ready)) unlinkSync(ready);
    const uv = spawnSync('uv', ['--version'], { windowsHide: true });
    if (uv.status === 0) {
      install('uv', ['venv', '--allow-existing', '--no-project', '--no-config', '--python', '3.12', directory]);
      install('uv', ['pip', 'sync', '--no-config', '--python', python, '--require-hashes', requirements]);
      install('uv', ['pip', 'install', '--no-config', '--python', python, '--no-deps', wheel]);
      install('uv', ['pip', 'check', '--python', python]);
    } else {
      const base = [windows ? 'python' : 'python3', 'python3.12', 'python'].find(name =>
        spawnSync(name, ['-I', '-c', 'import sys; sys.exit(sys.version_info < (3, 12))'],
          { windowsHide: true }).status === 0);
      if (!base) throw new Error('请先安装 uv 或带 venv、pip 的 Python 3.12+。');
      install(base, ['-I', '-m', 'venv', directory]);
      install(python, ['-I', '-m', 'pip', 'install', '--require-hashes', '-r', requirements]);
      install(python, ['-I', '-m', 'pip', 'install', '--no-deps', wheel]);
      install(python, ['-I', '-m', 'pip', 'check']);
    }
    install(python, ['-I', '-c', 'import fabloom, fabloom.cli, fabloom.mcp, sys; assert fabloom.__version__ == sys.argv[1]', version]);
    writeFileSync(ready, hash, { flag: 'wx' });
    return python;
  } finally {
    unlinkSync(lock);
  }
}

try {
  const args = process.argv.slice(2);
  const python = ensureRuntime();
  const result = spawnSync(python, ['-I', '-m', 'fabloom.cli', ...args], { stdio: 'inherit' });
  if (result.error) throw result.error;
  process.exitCode = result.status ?? 1;
} catch (error) {
  console.error(`Fabloom-Plus 启动失败，${error.message}`);
  process.exitCode = 2;
}
