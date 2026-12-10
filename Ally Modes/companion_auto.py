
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


def desk_connection(known,connected,panel_only,desk_audio_ready):
    if connected-known:return 'other'
    if connected==known:return 'PC' if desk_audio_ready else None
    if not connected and panel_only:return 'Handheld'
    return None


class DeskModeDetector:
    # Require a physical connection edge, including a saved edge missed while closed.
    def __init__(self, stable_polls=3):
        self.stable_polls=stable_polls
        self.signature=self.settled=self.pending=None
        self.count=0

    def seed(self, signature, state):
        self.signature=signature
        self.settled=state if state in ('PC','Handheld') else None
        self.pending=None
        self.count=0

    def observe(self, signature=None, state=None):
        if signature is not None and signature!=self.signature:
            self.signature=signature
            self.settled=None
            self.pending=None
            self.count=0
        if state is None or state==self.settled:
            self.pending=None
            self.count=0
            return None
        if state=='other':
            self.settled=self.pending=None
            self.count=0
            return None
        if state!=self.pending:
            self.pending=state
            self.count=0
        self.count+=1
        if self.count<self.stable_polls:return None
        previous=self.settled
        self.settled=state
        self.pending=None
        self.count=0
        return state if previous else None


DISPLAY_MODES = ('TV', 'Console')


def remembered_routes(raw):
    if not isinstance(raw, dict):
        raw = {}
    return {mode: {k: v for k, v in raw.get(mode, {}).items() if isinstance(v, str)}
            if isinstance(raw.get(mode), dict) else {} for mode in DISPLAY_MODES}


def arrival_mode(fallback, routes, key):
    """Off stays off; a display saved to both uses the selected fallback."""
    if fallback not in DISPLAY_MODES:
        return None
    matches = [mode for mode in DISPLAY_MODES if key in routes[mode]]
    return matches[0] if len(matches) == 1 else fallback


def approved_keys(legacy, routes):
    return set(legacy).union(*(routes[mode] for mode in DISPLAY_MODES))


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
    known={'Desk A','Desk B'}
    assert desk_connection(known,known,False,True)=='PC'
    assert desk_connection(known,known,True,False) is None
    assert desk_connection(known,set(),True,False)=='Handheld'
    assert desk_connection(known,set(),False,False) is None
    assert desk_connection(known,{'Desk A'},False,True) is None
    assert desk_connection(known,known|{'TV'},False,True)=='other'
    desk=DeskModeDetector()
    def samples(states,signature='saved desk'):return [desk.observe(signature,s) for s in states]
    assert samples(['PC']*3)==[None]*3
    assert samples(['Handheld',None,'Handheld','PC'])==[None]*4
    assert samples(['Handheld']*4)==[None,None,'Handheld',None]
    assert samples([None,'PC','PC','PC'])==[None,None,None,'PC']
    assert samples(['other','Handheld','Handheld','Handheld'])==[None]*4
    assert samples(['PC']*3,signature='different saved desk')==[None]*3
    desk=DeskModeDetector()
    desk.seed('saved desk','PC')
    assert samples(['Handheld']*3)==[None,None,'Handheld']
    desk.seed('saved desk','Handheld')
    assert samples(['Handheld']*3)==[None]*3
    assert samples(['PC']*3,signature='changed desk')==[None]*3
    desk.seed('saved desk','Handheld')
    assert samples(['other','PC','PC','PC'])==[None]*4
    print('Desk switches: baseline, debounce, audio delay, unrelated displays and profile changes passed.')
    print('TV arrivals: baseline, three-poll debounce, flap/scan failure, reconnection, ambiguity passed.')


    routes = remembered_routes({'TV': {'living':'Living Room', 'shared':'Shared'},
                                'Console': {'desk':'Gaming', 'shared':'Shared'}})
    assert arrival_mode(None, routes, 'living') is None
    assert arrival_mode('Console', routes, 'living') == 'TV'
    assert arrival_mode('TV', routes, 'desk') == 'Console'
    assert arrival_mode('TV', routes, 'shared') == 'TV'
    assert arrival_mode('Console', routes, 'shared') == 'Console'
    assert arrival_mode('TV', routes, 'unknown') == 'TV'
    assert approved_keys({'older':'Legacy DP'}, routes) == {'living','desk','shared','older'}
    assert remembered_routes({'TV':[], 'Console':{'invalid':7}})=={'TV':{},'Console':{}}
    assert arrival_action([dict(key='a',tech=5),dict(key='b',tech=5)],{'a','b'},set())==(None,[])
    print('Display routing: independent, shared, unknown, disabled, legacy and ambiguous cases passed.')
