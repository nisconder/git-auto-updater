"""Behavior tests against temporary local repositories; no network is used."""
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from git_auto_updater import GitAutoUpdater
from git_multi_updater import GitRepoManager, MultiRepoManager
from git_updater_core import GitUpdaterCore


class ConsoleTests(unittest.TestCase):
    def test_redirected_output_preserves_encodable_text_and_escapes_the_rest(self):
        message = '检测到更新 café €'
        for encoding in ('cp1252', 'utf-8'):
            with self.subTest(encoding=encoding), io.TextIOWrapper(io.BytesIO(), encoding=encoding) as stream:
                with patch('sys.stdout', stream):
                    GitRepoManager('demo', 'origin').log(message)
                    GitAutoUpdater('demo').core.log(message)
                    MultiRepoManager('unused').print_status()
                stream.flush()
                lines = stream.buffer.getvalue().decode(encoding).splitlines()
                expected = message.encode(encoding, 'backslashreplace').decode(encoding)
                self.assertTrue(lines[0].endswith('[demo] ' + expected))
                self.assertEqual(lines[1], expected)


class RepositoryUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Keep test commits independent of the user's identity and signing config.
        self.environment = patch.dict(os.environ, {
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_AUTHOR_NAME': 'Updater test',
            'GIT_AUTHOR_EMAIL': 'updater-test@example.invalid',
            'GIT_COMMITTER_NAME': 'Updater test',
            'GIT_COMMITTER_EMAIL': 'updater-test@example.invalid',
            'GIT_TERMINAL_PROMPT': '0',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.remote = self.root / 'remote.git'
        self.seed = self.root / 'seed'
        self.local = self.root / 'local'
        self.git(self.root, 'init', '--bare', str(self.remote))
        self.git(self.root, 'init', '--initial-branch=main', str(self.seed))
        (self.seed / 'tracked.txt').write_text('initial\n', encoding='utf-8')
        self.git(self.seed, 'add', '.')
        self.git(self.seed, 'commit', '-m', 'Initial commit')
        self.git(self.seed, 'remote', 'add', 'origin', str(self.remote))
        self.git(self.seed, 'push', '-u', 'origin', 'main')
        self.git(self.remote, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        self.git(self.root, 'clone', str(self.remote), str(self.local))
        self.messages = []
        self.updater = GitUpdaterCore(str(self.local), logger=self.messages.append)

    def git(self, cwd, *arguments):
        result = subprocess.run(
            ['git', *arguments], cwd=cwd, text=True, capture_output=True,
            timeout=15, check=True,
        )
        return result.stdout.strip()

    def advance_remote(self):
        (self.seed / 'tracked.txt').write_text('remote update\n', encoding='utf-8')
        self.git(self.seed, 'add', '.')
        self.git(self.seed, 'commit', '-m', 'Remote update')
        self.git(self.seed, 'push', 'origin', 'HEAD')
        return self.git(self.seed, 'rev-parse', 'HEAD')

    def test_fast_forward_and_no_change(self):
        target = self.advance_remote()
        self.assertTrue(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), target)
        self.assertFalse(self.updater.check_and_update())

    def test_differently_named_local_branch_uses_actual_upstream(self):
        self.git(self.local, 'branch', '-m', 'work')
        target = self.advance_remote()
        self.assertEqual(self.updater.get_upstream(), ('origin', 'refs/heads/main'))
        self.assertEqual(self.updater.get_remote_commit('origin'), target)
        self.assertTrue(self.updater.check_and_update())
        self.assertEqual(self.updater.get_current_branch(), 'work')
        self.assertEqual(self.updater.get_local_commit(), target)

    def test_remote_and_branch_names_with_slashes(self):
        self.git(self.seed, 'checkout', '-b', 'release/stable')
        self.git(self.seed, 'push', '-u', 'origin', 'release/stable')
        self.git(self.local, 'fetch', 'origin')
        self.git(self.local, 'checkout', '-b', 'work', '--track', 'origin/release/stable')
        self.git(self.local, 'remote', 'rename', 'origin', 'company/source')
        target = self.advance_remote()
        self.assertEqual(
            self.updater.get_upstream(), ('company/source', 'refs/heads/release/stable'),
        )
        self.assertTrue(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), target)

    def test_custom_fetch_refspec(self):
        self.git(self.local, 'config', 'remote.origin.fetch', '+refs/heads/*:refs/custom/*')
        self.git(self.local, 'fetch', 'origin')
        self.git(self.local, 'branch', '-m', 'work')
        target = self.advance_remote()
        self.assertTrue(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), target)

    def test_without_upstream_falls_back_to_same_named_branch(self):
        self.git(self.local, 'branch', '--unset-upstream')
        target = self.advance_remote()
        self.assertIsNone(self.updater.get_upstream())
        self.assertTrue(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), target)

    def test_dirty_tracked_work_is_preserved(self):
        before = self.updater.get_local_commit()
        (self.local / 'tracked.txt').write_text('local work\n', encoding='utf-8')
        self.advance_remote()
        self.assertFalse(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), before)
        self.assertEqual((self.local / 'tracked.txt').read_text(encoding='utf-8'), 'local work\n')

    def test_untracked_work_is_preserved(self):
        before = self.updater.get_local_commit()
        (self.local / 'draft.txt').write_text('local draft\n', encoding='utf-8')
        self.advance_remote()
        self.assertFalse(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), before)
        self.assertTrue((self.local / 'draft.txt').exists())

    def test_divergence_is_refused(self):
        (self.local / 'local.txt').write_text('local commit\n', encoding='utf-8')
        self.git(self.local, 'add', '.')
        self.git(self.local, 'commit', '-m', 'Local update')
        before = self.updater.get_local_commit()
        self.advance_remote()
        self.assertFalse(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), before)
        self.assertFalse((self.local / '.git' / 'MERGE_HEAD').exists())

    def test_detached_head_is_preserved(self):
        self.git(self.local, 'checkout', '--detach')
        before = self.updater.get_local_commit()
        self.advance_remote()
        self.assertFalse(self.updater.check_and_update())
        self.assertEqual(self.updater.get_local_commit(), before)

    def test_first_clone(self):
        destination = self.root / 'first-clone'
        updater = GitUpdaterCore(str(destination), remote_url=str(self.remote), logger=lambda _: None)
        self.assertTrue(updater.clone_if_not_exists())
        self.assertEqual(updater.get_local_commit(), self.updater.get_local_commit())
        self.assertFalse(updater.clone_if_not_exists())

    def test_multi_repo_wrapper_uses_upstream_with_configured_url(self):
        self.git(self.local, 'branch', '-m', 'work')
        target = self.advance_remote()
        updater = GitRepoManager(str(self.local), str(self.remote))
        self.assertTrue(updater.check_and_update())
        self.assertEqual(updater.get_local_commit(), target)

    def run_multi_once(self, *repos):
        config = self.root / 'repos.txt'
        config.write_text(''.join(f'{local}|{remote}\n' for local, remote in repos), encoding='utf-8')
        return subprocess.run(
            [sys.executable, str(ROOT / 'src' / 'git_multi_updater.py'), '--once', '--config', str(config)],
            cwd=self.root, capture_output=True, encoding='utf-8', timeout=30,
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )

    def test_multi_once_clones_nested_relative_destination_exactly_once(self):
        relative = Path('workspace') / 'project'
        result = self.run_multi_once((relative, self.remote))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(self.root / relative, 'rev-parse', 'HEAD'), self.updater.get_local_commit())
        self.assertFalse((self.root / relative.parent / relative).exists())

    def test_multi_once_clone_no_change_and_fast_forward_succeed(self):
        destination = self.root / 'new-clone'
        repo = (destination, self.remote)
        for _ in range(2):
            result = self.run_multi_once(repo)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = self.advance_remote()
        result = self.run_multi_once(repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(destination, 'rev-parse', 'HEAD'), target)

    def test_multi_once_clone_failure_still_processes_other_repos(self):
        destination = self.root / 'healthy-clone'
        result = self.run_multi_once(
            (self.root / 'failed-clone', self.root / 'missing.git'), (destination, self.remote),
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('克隆失败', result.stdout)
        self.assertEqual(self.git(destination, 'rev-parse', 'HEAD'), self.updater.get_local_commit())

    def test_multi_once_failed_remote_check_and_refused_update_fail(self):
        result = self.run_multi_once((self.local, self.root / 'missing.git'))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('无法获取提交信息', result.stdout)
        self.advance_remote()
        (self.local / 'draft.txt').write_text('local work', encoding='utf-8')
        result = self.run_multi_once((self.local, self.remote))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue((self.local / 'draft.txt').exists())

    def test_multi_once_worker_exception_fails(self):
        parent = self.root / 'plain-file'
        parent.touch()
        result = self.run_multi_once((parent / 'local', self.remote))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('任务执行异常', result.stdout)

    def test_multi_once_requires_configured_repos(self):
        result = self.run_multi_once()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)


class TimeoutTests(unittest.TestCase):
    def test_hanging_command_returns_failure_within_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            updater = GitUpdaterCore(directory, command_timeout=0.15)
            started = time.monotonic()
            success, output = updater.run_command([
                sys.executable, '-c', 'import time; time.sleep(10)',
            ])
        self.assertFalse(success)
        self.assertIn('超时', output)
        self.assertLess(time.monotonic() - started, 5)

    def test_timeout_terminates_descendants_holding_output_pipes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child_started = root / 'child-started'
            child_finished = root / 'child-finished'
            child_script = (
                'import time; from pathlib import Path; '
                f'Path({str(child_started)!r}).write_text("started"); '
                'time.sleep(2); '
                f'Path({str(child_finished)!r}).write_text("finished")'
            )
            parent_script = (
                'import subprocess, sys, time; '
                f'subprocess.Popen([sys.executable, "-c", {child_script!r}]); '
                'time.sleep(10)'
            )
            updater = GitUpdaterCore(directory, command_timeout=0.6)
            started = time.monotonic()
            success, output = updater.run_command([sys.executable, '-c', parent_script])
            self.assertFalse(success)
            self.assertIn('超时', output)
            self.assertTrue(child_started.exists(), 'the descendant must actually have started')
            self.assertLess(time.monotonic() - started, 5)
            time.sleep(2)
            self.assertFalse(child_finished.exists(), 'the descendant survived the command timeout')

    def test_invalid_api_timeouts_are_rejected(self):
        for timeout in (0, -1, float('inf'), float('nan')):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                GitUpdaterCore('.', command_timeout=timeout)

    def test_timeout_is_forwarded_by_both_wrappers(self):
        updater = GitAutoUpdater('.', command_timeout=7)
        self.assertEqual(updater.core.command_timeout, 7)
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'repos.txt'
            config.write_text(f'{directory}|example.invalid/repo.git\n', encoding='utf-8')
            manager = MultiRepoManager(str(config), command_timeout=9)
            manager.load_config()
            self.assertEqual(manager.repos[0].command_timeout, 9)

    def test_invalid_cli_timeouts_are_rejected(self):
        commands = [
            [sys.executable, str(ROOT / 'src' / 'git_auto_updater.py'), 'dummy_repo'],
            [sys.executable, str(ROOT / 'src' / 'git_multi_updater.py')],
        ]
        for command in commands:
            for value in ('0', '-1', 'invalid'):
                with self.subTest(command=command, value=value):
                    result = subprocess.run(
                        [*command, '--command-timeout', value, '--once'],
                        text=True, capture_output=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, 2)
                    self.assertIn('command timeout must be a positive integer', result.stderr)


if __name__ == '__main__':
    unittest.main()
