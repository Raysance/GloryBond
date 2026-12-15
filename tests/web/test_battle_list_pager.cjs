const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = ['battle_list_history.js', 'battle_list_pager.js'].map(name =>
    fs.readFileSync(path.join(__dirname, '../../src/glorybond/apps/web/templates/CommonPages', name), 'utf8')).join('\n');

function fixture({intersection = true, idle = true, state = null} = {}) {
    const observers = [], tasks = new Map(), frames = new Map(), listeners = {};
    let serial = 0, top = 1500, reads = 0;
    const queue = map => callback => { map.set(++serial, callback); return serial; };
    class Element {
        constructor() { this.children = []; this.events = {}; this.style = {}; this.parent = null; }
        appendChild(child) { child.remove(); this.children.push(child); child.parent = this; }
        get parentElement() { return this.parent; }
        get isConnected() { return !!this.parent; }
        getElementsByClassName(name) { return this.children.filter(child => child.className === name); }
        addEventListener(type, handler) { this.events[type] = handler; }
        getBoundingClientRect() { reads++; return {top}; }
        remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); this.parent = null; }
    }
    const scope = {
        document: {createElement: () => new Element(), querySelector: () => null},
        window: {innerHeight: 900, scrollY: 0, scrollBy(x, y) { this.scrollY += y; },
            history: {state, replaceState(value) { this.state = value; }},
            location: {assign(url) { this.url = url; }},
            addEventListener(type, cb) { listeners[type] = cb; }, removeEventListener(type) { delete listeners[type]; }},
        setTimeout: queue(tasks), clearTimeout: id => tasks.delete(id),
        requestAnimationFrame: queue(frames), cancelAnimationFrame: id => frames.delete(id),
        IntersectionObserver: class {
            constructor(callback, options) { this.callback = callback; this.options = options; this.disconnected = false; observers.push(this); }
            observe() { this.observations = (this.observations || 0) + 1; }
            unobserve() {}
            disconnect() { this.disconnected = true; }
        }
    };
    if (intersection) scope.window.IntersectionObserver = scope.IntersectionObserver;
    if (idle) Object.assign(scope.window, {requestIdleCallback: queue(tasks), cancelIdleCallback: id => tasks.delete(id)});
    vm.createContext(scope); vm.runInContext(source, scope);
    const container = new Element();
    function renderer(total) {
        let rendered = 0;
        return size => {
            const end = Math.min(rendered + size, total);
            for (; rendered < end; rendered++) {
                const item = new Element();
                item.className = 'battle-item';
                item.offset = rendered * 100;
                item.getBoundingClientRect = () => ({top: item.offset - scope.window.scrollY});
                container.appendChild(item);
            }
            return rendered < total;
        };
    }
    function flush(map) { const callbacks = [...map.values()]; map.clear(); callbacks.forEach(cb => cb()); }
    return {scope, container, renderer, observers, tasks, frames, listeners, setTop: value => top = value,
        reads: () => reads, flushTasks: () => flush(tasks), flushFrames: () => flush(frames),
        cards: () => container.children.filter(c => c.className !== 'battle-load-more').length,
        mount(total) { scope.mountBattleListPager(container, renderer(total)); }};
}

for (const idle of [true, false]) {
    const f = fixture({idle});
    f.mount(55);
    assert.equal(f.cards(), 20);
    const first = f.observers[0];
    assert.equal(first.options.rootMargin, '0px 0px 480px 0px');
    first.callback([{isIntersecting: true}]); first.callback([{isIntersecting: true}]);
    assert.equal(f.cards(), 20); // No DOM creation inside an intersection callback.
    assert.equal(f.tasks.size, 1);
    f.flushTasks(); assert.equal(f.cards(), 30);
    assert.equal(first.observations, 2); // A short batch can remain inside the prefetch range.
    first.callback([{isIntersecting: true}]);
    f.container.children.at(-1).events.click(); // Explicit click consumes a queued idle load once.
    f.flushTasks(); assert.equal(f.cards(), 40);
    first.callback([{isIntersecting: true}]);
    const staleLoad = [...f.tasks.values()][0];
    f.container.children = []; f.mount(25);
    assert.equal(first.disconnected, true); assert.equal(f.tasks.size, 0);
    staleLoad(); first.callback([{isIntersecting: true}]); f.flushTasks();
    assert.equal(f.cards(), 20); // A filter replacement invalidates old work.
    f.observers[1].callback([{isIntersecting: true}]); f.flushTasks();
    assert.equal(f.cards(), 25); assert.equal(f.observers[1].disconnected, true);
    assert.equal(f.container.children.some(c => c.className === 'battle-load-more'), false);
    f.container.children = []; f.mount(0); assert.equal(f.container.children.length, 0);
}

const fallback = fixture({intersection: false, idle: false});
fallback.mount(45); fallback.flushFrames();
assert.equal(fallback.tasks.size, 0);
fallback.setTop(1200); // Preload before the visible bottom, including older browsers.
for (let i = 0; i < 30; i++) fallback.listeners.scroll();
assert.equal(fallback.frames.size, 1);
const reads = fallback.reads(); fallback.flushFrames();
assert.equal(fallback.reads() - reads, 1); fallback.flushTasks(); assert.equal(fallback.cards(), 30);
fallback.container.children = []; fallback.mount(2);
assert.equal(fallback.frames.size, 0); assert.equal(fallback.listeners.scroll, undefined);
assert.equal(fallback.listeners.resize, undefined);
console.log('Battle paging: prefetch, coalescing, manual load, cancellation, fallback and completion passed');

const list = Array.from({length: 80}, (_, i) => ({gameSeq: String(i), roleId: '1'}));
list[43] = {gameSeq: '-9223372036854775806', roleId: '9007199254740993'};
list[44] = {...list[43], roleId: '2'};
const original = fixture({state: {other: true}});
original.mount(80);
for (let i = 0; i < 3; i++) original.container.children.at(-1).events.click();
const page = original.scope.window;
page.scrollY = 4035;
const card = original.container.children[43];
original.scope.openBattleDetail('/jump-battle', {}, card, list[43], {map: '排位赛', today: true});
assert.equal(page.location.url, '/jump-battle');
const saved = page.history.state;
assert.equal(saved.battleListReturn.top, 265);
assert.equal(saved.battleListReturn.count, 50);
assert.equal(saved.battleListReturn.map, '排位赛');
assert.equal(saved.battleListReturn.today, true);

// A back/forward cache hit keeps the current DOM. No duplicate rows or automatic re-filter.
page.scrollY = 0;
original.listeners.pageshow({persisted: true});
original.flushFrames();
assert.equal(page.scrollY, 4035);
assert.equal(original.cards(), 50);
assert.equal(page.history.state.other, true);
assert.equal(page.history.state.battleListReturn, undefined);

// A full rebuild can have different heights and a different order for the same game.
const rebuilt = fixture({state: saved});
const ordered = list.toReversed();
rebuilt.scope.mountBattleListPager(rebuilt.container, rebuilt.renderer(ordered.length), ordered);
assert.equal(rebuilt.cards(), 50);
rebuilt.flushFrames();
const target = rebuilt.container.children[ordered.indexOf(list[43])];
target.offset += 78;
rebuilt.flushFrames();
assert.equal(target.getBoundingClientRect().top, 265);
rebuilt.listeners.wheel();
assert.equal(rebuilt.frames.size, 0);
rebuilt.container.children = [];
rebuilt.scope.mountBattleListPager(rebuilt.container, rebuilt.renderer(80), list);
assert.equal(rebuilt.cards(), 20); // A later filter change must not reapply the return state.
page.history.replaceState = () => { throw new Error('restricted'); };
original.scope.openBattleDetail('/other', {}, card, list[43], {});
assert.equal(page.location.url, '/other');
console.log('Battle history: cached and rebuilt lists, role-specific positions, layout shifts and user scroll passed');
