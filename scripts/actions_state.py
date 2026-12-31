"""Keep an encrypted DATA_DIR checkpoint on a separate GitHub branch.

No cache/artifact is the authoritative state. Publish a running marker before
remote mutations; an interrupted runner must never silently reuse an old copy.
This adapter only moves state: the existing CLI owns crawl/upload behavior.
"""

import argparse
import base64
import gzip
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from urllib.parse import quote
import uuid

import requests
from cryptography.fernet import Fernet, InvalidToken

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.storage.json_files import atomic_json  # noqa: E402
from src.storage.state import SyncState, sync_lock  # noqa: E402

BRANCH = 'pipeline-state'
CHECKPOINT = '.pipeline/checkpoint.json'
SESSION = ROOT / '.actions-state' / 'session.json'
MAX_PLAIN = 40 * 1024 * 1024
MAX_COMPRESSED = 8 * 1024 * 1024
ROOT_FILES = {
    'manifest.json', 'upload-state.json', 'ai-resources.json',
    'scrape-index.json', 'crawl-state.json', 'assistant-last-response.json',
    'scheduler-state.json', 'scrape-audit.json',
}
FOLDERS = {
    'articles': '.md', 'sync-payloads': '.md', 'answers': '.json',
    'runs': '.json', 'scheduled-runs': '.json',
}


class StateError(RuntimeError):
    pass


def required(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        raise StateError(f'{name} must be configured')
    return value


def store_id(value: str) -> str:
    if not re.fullmatch(r'fileSearchStores/[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', value):
        raise StateError('VECTOR_STORE_ID must be a Gemini fileSearchStores/... name; vs_... is OpenAI')
    return value


def allowed(name: str) -> bool:
    path = PurePosixPath(name)
    if '\\' in name or path.is_absolute() or '..' in path.parts or str(path) != name:
        return False
    return name in ROOT_FILES or (
        len(path.parts) == 2 and path.parts[0] in FOLDERS
        and path.suffix == FOLDERS[path.parts[0]]
    )


def collect(directory: Path) -> dict[str, str]:
    files = {}
    total = 0
    for path in directory.rglob('*'):
        name = path.relative_to(directory).as_posix()
        if path.is_symlink():
            raise StateError('Symlinks are not supported in DATA_DIR')
        if not path.is_file() or not allowed(name):
            continue
        total += path.stat().st_size
        if total > MAX_PLAIN // 2:
            raise StateError('State exceeds the small-job limit; archive old run/answer records first')
        files[name] = base64.b64encode(path.read_bytes()).decode('ascii')
    return files


def restore(directory: Path, files: dict[str, str]) -> None:
    if directory.exists() and any(directory.iterdir()):
        raise StateError('Restore requires a new, empty DATA_DIR; existing local data will not be overwritten')
    decoded = {}
    for name, content in files.items():
        if not isinstance(name, str) or not allowed(name) or not isinstance(content, str):
            raise StateError('Checkpoint contains an unsupported state path')
        decoded[name] = base64.b64decode(content, validate=True)
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in decoded.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


class Checkpoints:
    def __init__(self, repository: str):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
            raise StateError('Set GITHUB_REPOSITORY to owner/repo')
        self.repository = repository
        self.url = f'https://api.github.com/repos/{repository}'
        self.http = requests.Session()
        self.http.headers.update({
            'Authorization': f'Bearer {required("GH_TOKEN")}',
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
        })
        self.cipher = Fernet(required('STATE_ENCRYPTION_KEY').encode('ascii'))
        self.branch_exists = False

    def request(self, method: str, path: str, *, missing: bool = False, **kwargs):
        try:
            response = self.http.request(method, self.url + path, timeout=60, **kwargs)
        except requests.RequestException:
            raise StateError('GitHub request failed; preserve state and inspect the checkpoint before retrying') from None
        if missing and response.status_code == 404:
            return None
        if not response.ok:
            # Never print request headers, bodies, API response text or tokens.
            raise StateError(f'GitHub state request returned HTTP {response.status_code}; check permissions or concurrent writes')
        return response.json()

    def load(self):
        self.branch_exists = self.request('GET', f'/git/ref/heads/{BRANCH}', missing=True) is not None
        if not self.branch_exists:
            return None, None
        metadata = self.request('GET', f'/contents/{CHECKPOINT}', params={'ref': BRANCH}, missing=True)
        if metadata is None:
            return None, None
        if metadata.get('type') != 'file' or metadata.get('size', 0) > MAX_COMPRESSED * 3:
            raise StateError('Invalid or oversized checkpoint file')
        # Blob API also supports files larger than the Contents API inline limit.
        blob = self.request('GET', f'/git/blobs/{metadata["sha"]}')
        envelope = json.loads(base64.b64decode(blob['content']))
        if envelope.get('schema_version') != 1:
            raise StateError('Unsupported checkpoint schema')
        try:
            compressed = self.cipher.decrypt(envelope['encrypted_state'].encode('ascii'))
        except InvalidToken:
            raise StateError('Cannot authenticate/decrypt state; restore the original STATE_ENCRYPTION_KEY') from None
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            plaintext = stream.read(MAX_PLAIN + 1)
        if len(plaintext) > MAX_PLAIN:
            raise StateError('Decrypted state exceeds the small-job limit')
        state = json.loads(plaintext)
        if state.get('repository') != self.repository or not isinstance(state.get('files'), dict):
            raise StateError('Checkpoint belongs to another repository or is incomplete')
        return state, metadata['sha']

    def save(self, state: dict, sha: str | None) -> str:
        compressed = gzip.compress(json.dumps(state, ensure_ascii=False).encode('utf-8'))
        if len(compressed) > MAX_COMPRESSED:
            raise StateError('Compressed state exceeds 8 MiB; preserve DATA_DIR and reduce old evidence before saving')
        envelope = json.dumps({
            'schema_version': 1,
            'encrypted_state': self.cipher.encrypt(compressed).decode('ascii'),
        }).encode('utf-8')
        if not self.branch_exists:
            info = self.request('GET', '')
            branch = quote(info['default_branch'], safe='')
            head = self.request('GET', f'/git/ref/heads/{branch}')
            self.request('POST', '/git/refs', json={
                'ref': f'refs/heads/{BRANCH}', 'sha': head['object']['sha'],
            })
            self.branch_exists = True
        body = {
            'branch': BRANCH,
            'message': f'chore: save encrypted pipeline state ({state["phase"]})',
            'content': base64.b64encode(envelope).decode('ascii'),
        }
        if sha is not None:
            body['sha'] = sha
        # The expected blob SHA prevents overwriting a concurrent checkpoint.
        result = self.request('PUT', f'/contents/{CHECKPOINT}', json=body)
        return result['content']['sha']


def check_scope(state: dict, target: str) -> None:
    if state.get('vector_store_id') != target:
        raise StateError('Checkpoint and VECTOR_STORE_ID refer to different stores; do not reuse this state')


def seed(api: Checkpoints, directory: Path, replace_sha: str | None) -> None:
    previous, sha = api.load()
    if sha is not None and replace_sha != sha:
        raise StateError('Checkpoint already exists. Disable the schedule and reconcile before using --replace-sha')
    if replace_sha is not None and replace_sha != sha:
        raise StateError('Recovery SHA does not match the latest checkpoint')
    with sync_lock(directory):
        local = SyncState(directory)
        target = store_id(os.environ.get('VECTOR_STORE_ID', '').strip() or local.resources.get('vector_store_id', ''))
        if local.resources.get('vector_store_id') != target:
            raise StateError('Use the complete DATA_DIR that owns the selected Gemini store')
        if previous is not None:
            check_scope(previous, target)
        state = {
            'repository': api.repository, 'vector_store_id': target,
            'phase': 'ready', 'owner': 'local-seed', 'files': collect(directory),
        }
        result = api.save(state, sha)
    print(f'Encrypted state saved to {BRANCH}; checkpoint SHA: {result}')


def prepare(api: Checkpoints, directory: Path) -> None:
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise StateError('prepare is only for GitHub Actions; use seed to migrate local state')
    target = store_id(required('VECTOR_STORE_ID'))
    state, sha = api.load()
    if state is None:
        raise StateError('No checkpoint exists. Seed the complete local DATA_DIR before running this workflow')
    check_scope(state, target)
    if state.get('phase') != 'ready':
        raise StateError(f'Previous attempt has an uncertain outcome. Disable the schedule and reconcile. Checkpoint SHA: {sha}')
    restore(directory, state['files'])
    with sync_lock(directory):
        SyncState(directory)
    owner = f'{required("GITHUB_RUN_ID")}:{required("GITHUB_RUN_ATTEMPT")}'
    identifier = uuid.uuid4().hex
    state.update({'phase': 'running', 'owner': owner})
    running_sha = api.save(state, sha)
    atomic_json(SESSION, {
        'repository': api.repository, 'vector_store_id': target,
        'owner': owner, 'sha': running_sha, 'run_id': identifier,
    })
    with open(required('GITHUB_ENV'), 'a', encoding='utf-8') as stream:
        stream.write(f'PIPELINE_RUN_ID={identifier}\n')
    with open(required('GITHUB_OUTPUT'), 'a', encoding='utf-8') as stream:
        stream.write('prepared=true\n')
    print('State restored; running checkpoint committed before any crawl/upload')


def finish(api: Checkpoints, directory: Path) -> None:
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise StateError('finish is only for GitHub Actions')
    session = json.loads(SESSION.read_text(encoding='utf-8'))
    state, sha = api.load()
    if (state is None or sha != session['sha'] or state.get('phase') != 'running'
            or state.get('owner') != session['owner']):
        raise StateError('Running checkpoint changed; refusing to overwrite it')
    check_scope(state, store_id(required('VECTOR_STORE_ID')))
    record_path = directory / 'runs' / f'{session["run_id"]}.json'
    record = json.loads(record_path.read_text(encoding='utf-8')) if record_path.exists() else {}
    finalized = (
        record.get('run_id') == session['run_id']
        and record.get('status') in {'completed', 'incomplete'}
        and bool(record.get('finished_at_utc')) and type(record.get('exit_code')) is int
    )
    with sync_lock(directory):
        state.update({
            'phase': 'ready' if finalized else 'blocked',
            'files': collect(directory), 'last_run': record,
        })
        api.save(state, sha)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        counts = record.get('counts') or {}
        with open(summary, 'a', encoding='utf-8') as stream:
            stream.write(f'Pipeline run ID: `{session["run_id"]}`\n\n')
            stream.write(f'Encrypted checkpoint: **{state["phase"]}**\n\n')
            stream.write('| Counter | Result |\n| --- | --- |\n')
            for field in ('added', 'updated', 'skipped', 'failed', 'completed', 'discovery_pending'):
                value = counts.get(field)
                stream.write(f'| {field} | {value if value is not None else "not reported"} |\n')
    if not finalized:
        raise StateError('Latest state saved, but no final CLI result exists; reconcile before another upload')
    print('Encrypted checkpoint saved, including any pending journal/crawl cursor')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('seed', 'prepare', 'finish', 'download'))
    parser.add_argument('--repository', default=os.environ.get('GITHUB_REPOSITORY', ''))
    parser.add_argument('--data-dir', type=Path, default=Path(os.environ.get('DATA_DIR', str(ROOT / 'data'))))
    parser.add_argument('--replace-sha', help='Recovery only: replace this exact checkpoint after remote reconciliation')
    args = parser.parse_args()
    try:
        api = Checkpoints(args.repository)
        directory = args.data_dir.resolve()
        if args.command == 'seed':
            seed(api, directory, args.replace_sha)
        elif args.command == 'prepare':
            prepare(api, directory)
        elif args.command == 'finish':
            finish(api, directory)
        else:
            state, sha = api.load()
            if state is None:
                raise StateError('No checkpoint exists')
            restore(directory, state['files'])
            print(f'State downloaded for inspection. Phase: {state["phase"]}; checkpoint SHA: {sha}')
            print('Do not sync an uncertain snapshot until its remote operations have been reconciled')
    except StateError as exc:
        print(f'State error: {exc}', file=sys.stderr)
        return 1
    except Exception as exc:
        print(f'State operation failed ({type(exc).__name__}); preserve local and remote state', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
