
"""Debounce new wired display arrivals without performing any mode changes."""

class TvArrivalDetector:
    """Call observe() with a set (or other iterable) of qualified TV keys.

    A failed scan should be passed as None, not an empty set: only a confirmed
    absence can re-arm a previously handled TV. Create a fresh instance when
    arming or changing the automatic mode.
    """

    def __init__(self, stable_polls=3):
        if stable_polls < 1:
            raise ValueError('stable_polls must be positive')
        self.stable_polls = stable_polls
        self._settled = None
        self._pending = None
        self._count = 0

    def observe(self, keys):
        keys=None if keys is None else frozenset(keys)
        arrived=self.arrivals(keys)
        return next(iter(arrived)) if arrived and len(keys)==1 else None

    def arrivals(self, keys):
        if keys is None:
            self._pending = None
            self._count = 0
            return None

        observed = frozenset(keys)
        if self._settled is None:
            # A TV already connected when the option is enabled is not new.
            self._settled = observed
            return None
        if observed == self._settled:
            self._pending = None
            self._count = 0
            return None
        if observed != self._pending:
            self._pending = observed
            self._count = 1
        else:
            self._count += 1
        if self._count < self.stable_polls:
            return None

        prior = self._settled
        self._settled = observed
        self._pending = None
        self._count = 0
        return observed-prior


def auto_candidates(devices,approved):
    return [x for x in devices if x['tech']==5 or x['key'] in approved]


def arrival_action(devices,arrived,approved):
    if not arrived:return None,[]
    trusted=auto_candidates(devices,approved)
    if len(trusted)==1 and trusted[0]['key'] in arrived:return trusted[0]['key'],[]
    if trusted:return None,[]
    return None,[x for x in devices if x['key'] in arrived]


if __name__ == '__main__':
    detector = TvArrivalDetector()
    assert [detector.observe(x) for x in ((), ('TV-A',), ('TV-A',), ('TV-A',), ('TV-A',))] == [
        None, None, None, 'TV-A', None]
    assert all(detector.observe(x) is None for x in ((), None, ('TV-A',), (), (), ('TV-A',)))
    assert all(detector.observe(()) is None for _ in range(3))
    assert [detector.observe(('TV-A',)) for _ in range(3)] == [None, None, 'TV-A']
    assert all(detector.observe(('TV-A', 'TV-B')) is None for _ in range(3))
    assert all(detector.observe(('TV-B',)) is None for _ in range(4))
    assert [detector.observe(('TV-C',)) for _ in range(3)] == [None, None, 'TV-C']

    detector = TvArrivalDetector()
    assert all(detector.observe(x) is None for x in (None, ('already connected',), ('already connected',)))
    assert [detector.observe(x) for x in (('late',), ('late',), None, ('late',), ('late',), ('late',))] == [
        None, None, None, None, None, 'late']
    print('TV arrivals: baseline, three-poll debounce, flap/scan failure, reconnection, ambiguity passed.')

