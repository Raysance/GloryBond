const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const frames = new Map(), listeners = {}, animations = [];
let serial = 0, barHeight = 100, padding = 196, translate = 0, writes = 0, reduced = false;
const container = {
    style: {setProperty(name, value) { assert.equal(name, '--glass-top-space'); padding = parseFloat(value); writes++; }},
    getBoundingClientRect() { return {top: translate}; },
    animate(keyframes, options) {
        const animation = {keyframes, options, cancelled: false, finished: new Promise(() => {}), cancel() { this.cancelled = true; translate = 0; }};
        animations.push(animation); return animation;
    }
};
const scope = {
    document: {hidden: false, querySelector: selector => selector === '.container' ? container : {getBoundingClientRect: () => ({top: 16, height: barHeight})}},
    window: {innerWidth: 1200, getComputedStyle: () => ({paddingTop: `${padding}px`}), matchMedia: () => ({matches: reduced}),
        addEventListener(type, fn) { listeners[type] = fn; }},
    requestAnimationFrame(fn) { frames.set(++serial, fn); return serial; }, cancelAnimationFrame: id => frames.delete(id)
};
vm.createContext(scope);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../../src/glorybond/apps/web/templates/CommonPages/glass_motion.js'), 'utf8'), scope);
const update = scope.createGlassTopSpacing('#top', '--glass-top-space');
function flush() { const callbacks = [...frames.values()]; frames.clear(); callbacks.forEach(fn => fn()); }
update.observe(); update(); update(); assert.equal(frames.size, 1); flush();
assert.equal(padding, 134); assert.equal(animations.length, 0); // Initial position is immediate.
update(); flush(); assert.equal(writes, 1); // Observer repeats don't restart motion or invalidate styles.
barHeight = 200; update(); flush();
assert.equal(padding, 234); assert.equal(animations.length, 1);
assert.equal(animations[0].keyframes[0].transform, 'translateY(-100px)');
translate = -40; barHeight = 100; update(); flush();
assert.equal(animations[0].cancelled, true);
assert.equal(animations[1].keyframes[0].transform, 'translateY(60px)'); // Continue from the displayed position.
listeners.pagehide(); assert.equal(animations[1].cancelled, true);
barHeight = 120; scope.window.innerWidth = 390; listeners.resize(); flush();
assert.equal(padding, 150); assert.equal(animations.length, 2); // A responsive resize doesn't animate stale geometry.
reduced = true; barHeight = 150; update(); flush();
assert.equal(padding, 180); assert.equal(animations.length, 2);
update(); listeners.pagehide(); assert.equal(frames.size, 0);
listeners.pageshow(); flush(); assert.equal(padding, 180);
console.log('Glass spacing: coalescing, interruption, resize, reduced motion and page restoration passed');
