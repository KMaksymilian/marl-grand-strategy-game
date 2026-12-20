"""Durable, content-addressed artifacts for independently simulated matrix cells."""
from dataclasses import dataclass
import csv
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from .journal import _sync_directory


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return sha256(canonical(value)).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            import os
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
        _sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, data):
    atomic_bytes(path, canonical(data))


def freeze(path, value):
    """An existing experiment definition may be resumed, never silently replaced."""
    if Path(path).exists():
        if canonical(read_json(path)) != canonical(value):
            raise ValueError(f'cannot resume changed definition: {path}')
    else:
        atomic_json(path, value)


@dataclass(frozen=True)
class Game:
    spec: dict
    payload: object

    @property
    def key(self):
        return digest(self.spec)


class MatrixJournal:
    """Single-controller journal. Workers own distinct content-addressed files.

    A failed or interrupted job never publishes a success artifact. Completed
    files are validated before reuse. Failure files preserve the last diagnostic;
    their presence does not count as completion.
    """
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)

    def result(self, game):
        path = self.path / f'{game.key}.json'
        if not path.exists():
            return None
        row = read_json(path)
        if (row.get('game_id') != game.key or canonical(row.get('spec')) != canonical(game.spec)
                or row.get('result_sha256') != digest(row.get('result'))):
            raise ValueError(f'invalid matrix artifact: {path}')
        if not isinstance(row.get('result'), dict):
            raise ValueError(f'non-object game result: {path}')
        return row

    def missing(self, games):
        expected = {game.key for game in games}
        if len(expected) != len(games):
            raise ValueError('duplicate physical game keys')
        extra = {p.stem for p in self.path.glob('*.json')} - expected
        if extra:
            raise ValueError(f'unexpected or duplicate game artifact: {sorted(extra)}')
        return [game for game in games if self.result(game) is None]

    def collect(self, games):
        missing = self.missing(games)
        if missing:
            raise RuntimeError(f'missing {len(missing)} game results; first {missing[0].key}')
        return [self.result(game) for game in games]

    def run(self, game, play):
        if self.result(game) is not None:
            raise ValueError(f'attempt to repeat completed game: {game.key}')
        try:
            result = play(game.payload)
            if not isinstance(result, dict):
                raise ValueError('non-object game result')
            row = dict(game_id=game.key, spec=game.spec, result=result, result_sha256=digest(result))
            atomic_json(self.path / f'{game.key}.json', row)
            (self.path / 'errors' / f'{game.key}.json').unlink(missing_ok=True)
            return game.key
        except Exception as exc:
            atomic_json(self.path / 'errors' / f'{game.key}.json',
                        dict(game_id=game.key, spec=game.spec, error=type(exc).__name__, detail=str(exc)))
            raise


def export_csv(path, rows):
    """One row per physical game-seat; mappings remain machine-readable JSON."""
    from io import StringIO
    records = []
    for row in rows:
        result, spec = row['result'], row['spec']
        for seat, faction in enumerate(result['factions']):
            records.append(dict(game_id=row['game_id'], seat=seat, **spec, **faction))
    fields = sorted({key for row in records for key in row})
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows({k: canonical(v).decode('utf-8') if isinstance(v, (dict, list, tuple)) else v
                      for k, v in row.items()} for row in records)
    atomic_bytes(path, stream.getvalue().encode('utf-8'))
