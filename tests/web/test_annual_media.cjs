const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.resolve(__dirname, '../../src/glorybond/apps/web/templates/CommonPages/AnnualReport');
function script(file, globals) {
    const scope = vm.createContext(globals);
    vm.runInContext(readFileSync(path.join(root, file), 'utf8'), scope, {filename: file});
    return scope;
}

function soundStage({delayed = false, hasVoice = true} = {}) {
    const button = {setAttribute() {}}, listeners = {}, requests = [], started = [];
    const register = (name, callback) => { listeners[name] = callback; };
    const sounds = {valley:'theme', confirm:'confirm', click:'click', switch:'switch', cancel:'cancel'};
    if (hasVoice) sounds.voice = 'voice';
    let finish;
    class AudioContext {
        state = 'running';
        currentTime = 0;
        async suspend() { this.state = 'suspended'; }
        async resume() { this.state = 'running'; }
        createGain() {
            const gain = {value:1, cancelScheduledValues() {}, setTargetAtTime(v) { this.value = v; }};
            return {gain, connect() {}, disconnect() {}};
        }
        createBufferSource() {
            return {
                connect(out) { this.out = out; }, disconnect() {},
                start() { started.push(this); },
                stop() { this.stopped = true; this.onended(); },
            };
        }
        decodeAudioData(raw, accept) { accept(raw); }
    }
    const page = script('sound.js', {
        $: () => button, sounds, performance, S:{page:0, verseAt:2}, T:0, reduce:false,
        window:{AudioContext, addEventListener:register},
        document:{hidden:false, addEventListener:register},
        async fetch(path) {
            requests.push(path);
            if (path === 'voice' && delayed) await new Promise(done => { finish = done; });
            return {ok:true, arrayBuffer:async () => path};
        },
    });
    const flush = () => new Promise(resolve => setImmediate(resolve));
    return {
        page, requests, started, listeners,
        toggle:async () => { await button.onclick(); await flush(); },
        go:async n => { page.S.page = n; page.soundPage(n); await flush(); page.playFinaleVoice(); },
        voices:() => started.filter(node => node.buffer === 'voice'),
        deliver:async () => { finish(); await flush(); page.playFinaleVoice(); },
    };
}

test('The finale voice tracks the caption once and ducks music independently of clicks', async () => {
    const {page, go, toggle, requests, voices, started} = soundStage();
    await go(9);
    assert.deepEqual(requests, []);
    await go(8);
    await toggle();
    assert(!requests.includes('voice'));
    const theme = started.find(n => n.loop).out.gain, normal = theme.value;
    await go(9);
    assert(requests.includes('voice'));
    assert.equal(voices().length, 0);
    page.T = 2;
    page.playFinaleVoice();
    assert(theme.value > 0 && theme.value < normal);
    for (let j = 0; j < 5; j++) page.playRecording('click', 'click');
    assert(!voices()[0].stopped);
    voices()[0].onended();
    assert.equal(theme.value, normal);
    await go(9);
    assert.equal(voices().length, 1);
    await go(8);
    await go(9);
    assert.equal(voices().length, 2);
    assert.equal(requests.filter(r => r === 'voice').length, 1);
    await go(0);
    assert(voices()[1].stopped);
    assert.equal(theme.value, normal);
});

test('Late downloads never speak after leaving or muting, including reduced motion', async () => {
    for (const leave of [true, false]) {
        const {page, go, toggle, voices, deliver, listeners} = soundStage({delayed:true});
        page.reduce = true;
        await toggle();
        await go(9);
        if (leave) await go(8);
        else await toggle();
        await deliver();
        assert.equal(voices().length, 0);
        if (leave) await go(9);
        else await toggle();
        page.playFinaleVoice();
        assert.equal(voices().length, 1);
        page.document.hidden = true;
        listeners.visibilitychange();
        assert(voices()[0].stopped);
        page.document.hidden = false;
        listeners.visibilitychange();
        page.playFinaleVoice();
        assert.equal(voices().length, 1);
        await go(8);
        await go(9);
        await toggle();
        assert(voices()[1].stopped);
    }
    const silent = soundStage({hasVoice:false});
    await silent.toggle();
    await silent.go(9);
    assert(!silent.requests.includes('voice'));
});

function fallback(lane, {reduce = false, supported = true, offline = false} = {}) {
    const videos = [];
    const page = script('canyon.js', {
        reduce, topLane: lane, S: {movie: true, launch: true},
        $(id) {
            if (id === 'duels') return {textContent:JSON.stringify({0:'assets/duel-0.mp4',2:'assets/duel-2.mp4',3:'assets/duel-3.mp4'})};
            const clip = id === 'descent' ? String(lane) : 'roam';
            return {textContent: offline ? 'RkxJR0hU' : 'assets/' + clip + '.mp4'};
        },
        document: {
            createElement(name) {
                assert.equal(name, 'video');
                const video = {
                    currentTime: 0, paused: true,
                    canPlayType(type) {
                        return supported && type.toLowerCase().includes('avc1.4d401f') ? 'probably' : '';
                    },
                    play() { this.paused = false; return Promise.resolve(); },
                    pause() { this.paused = true; },
                    setAttribute() {}, addEventListener() {},
                };
                videos.push(video);
                return video;
            }
        },
    });
    return {page, videos};
}

test('All five primary routes play the selected clip, pause on skip and restart at zero', () => {
    for (const lane of [0, 1, 2, 3, 4]) {
        const {page, videos} = fallback(lane);
        page.prepareDescent();
        assert.equal(page.launchDescent(), true);
        const [clip] = videos;
        assert.equal(clip.src, 'assets/' + lane + '.mp4');
        assert.equal(clip.paused, false);
        assert.ok(clip.muted && clip.playsInline);
        clip.currentTime = 3;
        page.pauseDescent();
        assert.ok(clip.paused);
        assert.ok(page.launchDescent());
        assert.equal(clip.currentTime, 0);
        assert.equal(videos.length, 1);
        page.pauseDescent();
        if (lane === 1) {
            page.playAmbient(1);
            assert.equal(videos[1].src, 'assets/roam.mp4');
            assert.ok(videos[1].loop && !videos[1].paused);
        }
    }
});

test('Offline video is embedded, unsupported codecs and reduced motion use stills', () => {
    const {page, videos} = fallback(4, {offline: true});
    assert.ok(page.launchDescent());
    assert.equal(videos[0].src, 'data:video/mp4;base64,RkxJR0hU');
    for (const options of [{reduce: true}, {supported: false}]) {
        const state = fallback(3, options);
        assert.equal(state.page.launchDescent(), false);
        state.page.playAmbient(1);
        assert.ok(state.videos.every(v => v.paused && !v.src));
    }
});

test('Hero 563 keeps the full face inside wide, narrow and three-panel crops', () => {
    const image = {width: 1600, height: 900};
    const cx = image.width * .6195, cy = image.height * .399;
    let source;
    const page = script('artwork.js', {
        min: Math.min, max: Math.max, C: (x, a, b) => Math.min(b, Math.max(a, x)),
        A: {p563: image},
        ctx: {drawImage(...args) { source = args; }},
    });
    for (const [w, h, ax, ay, zoom] of [
        [400, 440, .5, .49, 1.04], [400, 327, .701, .439, 1.04],
        [126, 133, .50, .345, 1.06], [148, 435, .50, .43, 1.04],
    ]) {
        page.printAt(563, 0, 0, w, h, ax, ay, zoom);
        const [pic, sx, sy, sw, sh] = source;
        assert.equal(pic, image);
        assert.ok(sx <= cx - 95 && sx + sw >= cx + 95, 'horizontal face bounds');
        assert.ok(sy <= cy - 134 && sy + sh >= cy + 134, 'vertical face bounds');
    }
});

test('The dual-character print keeps the right-hand face in the finale and poster', () => {
    let crop;
    const page = script('artwork.js', {
        min: Math.min, max: Math.max, C: (x, a, b) => Math.min(b, Math.max(a, x)),
        A: {p182: {width: 828, height: 652}}, ctx: {drawImage(...args) { crop = args; }},
    });
    for (const [w, h] of [[122, 435], [145, 402], [160, 328]]) {
        page.printAt(182, 0, 0, w, h, .5, .43, 1.04);
        const [, x, y, width, height] = crop;
        assert.ok(x > 300 && x <= 517 && x + width >= 623);
        assert.ok(y <= 162 && y + height >= 293);
    }
});

test('Compatibility clips loop combat without replaying the march', () => {
    const {page, videos} = fallback(0);
    for (const lane of [0, 2, 3]) {
        const previous = videos.at(-1);
        page.playAmbient(lane);
        if (previous) assert.ok(previous.paused);
        const video = videos.at(-1);
        assert.ok(video.loop && !video.paused);
        assert.equal(video.src, 'assets/duel-' + lane + '.mp4');
        page.pauseAmbient();
        assert.ok(video.paused);
    }
    page.playAmbient(4);
    assert.equal(videos.length, 3);
});

function mapView() {
    const context = vm.createContext({});
    const source = file => readFileSync(path.join(root, file), 'utf8');
    vm.runInContext(source('scene.js').split('let ctx,')[0] + '\n' +
        source('canyon.js') + '\n' + source('units.js').replace('@@UNIT_INDEX@@', '[]'), context);
    return context;
}

test('All five cameras land above the fight, with the wave inside the portrait frame', () => {
    const map = mapView();
    for (let i = 0; i < 5; i++) {
        const view = map.flight(1, i, 0, 0);
        const height = view.cam[1];
        assert.ok(i === 1 ? height > 27 && height < 32 : height > 35 && height < 39);
        if (i === 4) continue;
        const wave = map.laneWave([0, 2, 1, 2][i], view.routeSeconds, view.routeSeconds);
        for (const unit of wave) {
            const [x, y] = view.project([unit.x, 1.25, unit.z]);
            assert.ok(x > 26 && x < 374 && y > 195 && y < 490);
        }
    }
});

test('Support goes to farm first and keeps moving through mid and the friendly jungle back to farm', () => {
    const map = mapView();
    const approach = vm.runInContext('routeSeconds[1]', map);
    const loop = vm.runInContext('orbitSeconds', map);
    assert.equal(approach, 5);
    assert.equal(loop % 2, 0);
    const pose = t => map.flight(.46 + .54 * Math.min(1, t / approach), 1, 0, t,
        1, 1, Math.max(0, t - approach));
    const near = ([x,,z], a, b) => Math.hypot(x - a, z - b) < 6;
    for (let t = 1.5; t < approach; t += .1) assert.ok(pose(t).look[2] > 65);
    let last = pose(approach).look;
    assert.ok(near(last, 70, 71));
    const stops = [[30,34], [0,2], [-5,31], [3,52], [70,71]];
    for (let step = 1; step <= loop * 50; step++) {
        const view = pose(approach + step / 50), pos = view.look;
        const speed = 50 * Math.hypot(pos[0] - last[0], pos[2] - last[2]);
        assert.ok(speed > 2 && speed < 12, 'no stops or jumps');
        assert.ok(view.cam[1] > 27 && view.cam[1] < 36);
        assert.ok(pos[0] > -10 && pos[2] > 0, 'stay away from clash lane and enemy base');
        if (stops.length && near(pos, ...stops[0])) stops.shift();
        last = pos;
    }
    assert.equal(stops.length, 0);
    assert.deepEqual(pose(approach).pose, pose(approach + loop).pose);
    for (const t of [approach, approach + loop]) {
        const pre = pose(t - .001).look, at = pose(t).look, post = pose(t + .001).look;
        for (const axis of [0, 2]) {
            assert.ok(Math.abs(post[axis] + pre[axis] - 2 * at[axis]) < .0003);
        }
    }
});

test('Each lane sends one group per side, settles in facing pairs and stays in combat', () => {
    const map = mapView();
    for (const lane of [0, 1, 2]) {
        const duration = lane ? 7.5 : 6.5;
        const wave = age => map.laneWave(lane, age, duration);
        assert.equal(wave(0).length, 0);
        let previous = 0;
        for (let n = 0; n <= 240; n++) {
            const current = wave(duration * n / 240);
            assert.ok(current.length >= previous && current.length <= 6);
            previous = current.length;
        }
        const positions = wave(duration);
        assert.deepEqual(Array.from(positions, p => p.model), [0, 1, 0, 1, 2, 3]);
        for (let k = 0; k < 6; k += 2) {
            const a = positions[k], b = positions[k + 1];
            const distance = Math.hypot(a.x - b.x, a.z - b.z);
            assert.ok(k < 4 ? distance > 2 && distance < 3 : distance > 11);
            assert.ok((b.x - a.x) * a.dx + (b.z - a.z) * a.dz > distance - .01);
            assert.ok(a.dx * b.dx + a.dz * b.dz < -.99);
        }
        const striking = new Set(), hit = new Set(), firing = new Set();
        for (let i = 0; i <= 180; i++) {
            wave(duration + i / 24).forEach((p, j) => {
                assert.equal(p.x, positions[j].x);
                assert.equal(p.z, positions[j].z);
                map.laneCombat(p, {strike:29, swingTime:p.j === 2 ? 4/3 : 1, reaction:15, hitTime:.5});
                if (p.weight > 0 && p.frame < 29) striking.add(j);
                if (p.flash > 0) hit.add(j);
                if (p.bolt != null) firing.add(j);
            });
        }
        assert.equal(striking.size, 6);
        assert.equal(hit.size, 4);
        assert.equal(firing.size, 2);
        assert.equal(wave(300).length, 6);
    }
});

test('AI answers go straight to follow-up, with a retry only after a transient failure', async () => {
    const requests = [], elements = {};
    const element = () => ({
        children: [], addEventListener() {}, querySelectorAll() {return [];},
        classList: {remove() {}}, removeAttribute() {}, setAttribute() {},
        append(child) { this.children.push(child); },
        replaceChildren(...children) { this.children = children; },
    });
    const $ = id => elements[id] ??= element();
    const page = script('ask.js', {
        $, window: {}, online: true, shortLink: false, location: {hash: '#test'},
        document: {createElement: element},
        start: async () => {}, makeButton: (label, click) => ({label, click}),
        AbortController, setTimeout, clearTimeout,
        async fetch(path, options) {
            assert.equal(path, 'ask');
            requests.push(JSON.parse(options.body));
            if (requests.length === 2) return {ok: false, status: 503};
            const value = {text: '一起打了 5 局。', queried: true, through: '12-18', turn: 'next'};
            return {ok: true, text: async () => JSON.stringify({kind: 'done', value})};
        },
    });
    await page.inquire('一起打了几局');
    assert.deepEqual(requests[0], {q: '一起打了几局', scope: {}, turn: ''});
    assert.equal($('question').placeholder, '接着问…');
    const log = $('bodytext').children;
    assert.deepEqual(log[0].children.map(b => b.textContent), ['一起打了几局','一起打了 5 局。']);
    await page.inquire('其中几局是排位');
    assert.equal(requests[1].turn, 'next');
    assert.equal(log[1].children[2].label, '重试');
    await log[1].children[2].click();
    assert.deepEqual(requests[2], requests[1]);
    assert.equal(log.length, 2);
    assert.deepEqual(log[1].children.map(b => b.textContent), ['其中几局是排位','一起打了 5 局。']);
    assert.equal($('send').disabled, false);
});

test('Guessing uses unique personal answers and scores a visit once', () => {
    const page = script('quiz.js', {two:n=>String(n).padStart(2, '0')});
    const hours = Array.from({length:24}, () => [0, 0]);
    hours[23][0] = 3;
    const rows = ['青', '绿', '蓝'].map((name, i) => ({name, icon:String(i), days:4-i, late:i, n:4-i}));
    const sections = [
        {first:{name:'绿',choices:['青','绿','蓝']}},
        {rows,winner:1,tied:true,choices:[0,1,2]}, {}, {rows}, {hours},
        {}, {run:[]}, {rows:[{...rows[2], label:'最高评分', time:'01.01 08:00'}]},
        {rows:rows.map((p,i)=>({...p,first:{time:'01.0'+(i+1)+' 18:00'}}))}, {choice:[]}, {games:[]},
    ];
    const report = {personal:[1, 3, 7],shared:[2, 5, 12, 8],sections,summary:{n:9}};
    const q = page.reportQuestions(report);
    assert.equal(q[1].correct, 1);
    assert.equal(q[2], undefined, 'hourly distribution is readable immediately');
    assert.equal(q[3], undefined);
    assert.equal(q[12], undefined, 'the teammate book never asks a question');
    assert.equal(q[8], undefined, 'the calendar never asks who was first');
    assert.equal(q[5].options[q[5].correct].name, '青');
    assert.equal(q[7], undefined, 'three rarely used heroes cannot define a reliable MVP rate');
    const state = {page:1, mode:'quiz', answers:{}};
    const pool = {1:q[1],5:q[5]};
    page.markAnswer(state, q, -2);
    assert.equal(page.quizResult(state.answers).total, 0);
    page.markAnswer(state, q, 1);
    assert.equal(page.quizCaption(state, pool), '');
    page.markAnswer(state, q, 0);
    state.page = 5;
    page.markAnswer(state, q, (q[5].correct+1)%3);
    const result = page.quizResult(state.answers);
    assert.equal(result.total, 2);
    assert.equal(result.right, 1);
    assert.equal(result.accuracy, '50%');
    assert.equal(page.quizCaption(state, pool), '猜对 1 / 2 题 · 正确率 50%');
    assert.equal(page.quizCaption({...state,mode:'direct'}, pool), '');
    assert.equal(page.quizCaption({mode:'quiz',answers:{}}, {}), '');
    hours[8][0] = 3;
    sections[3] = {rows:[]};
    const thin = page.reportQuestions(report);
    assert.ok(!thin[2] && !thin[5] && !thin[12]);
});

test('Hero results compare rates and a streak only compares known lanes', () => {
    const page = script('quiz.js', {});
    const rows = [
        {name:'青',n:50,w:37,mvp:10}, {name:'蓝',n:35,w:20,mvp:9},
        {name:'红',n:12,w:5,mvp:4}, {name:'紫',n:2,w:2,mvp:2},
    ];
    const run = Array.from('青蓝青青红蓝', (name,i) => ({name,lane:i%2?'中路':'游走'}));
    const report = {personal:[3,6,7],shared:[],summary:{n:99}, sections:[
        {},{rows}, {}, {rows:[]}, {}, {}, {run,guess:{who:'旧问题'}}, {rows:[{}]}, {}, {choice:[]}, {games:[]}
    ]};
    const q = page.reportQuestions(report);
    assert.equal(q[3].options[q[3].correct].name, '青');
    assert.equal(q[7].options[q[7].correct].name, '红');
    assert.equal(q[7].options[q[7].correct].rate, 33.33);
    assert.match(q[6].title, /中路和游走/);
    assert.equal(q[6].options[q[6].correct].name, '一样多');
    assert.equal(page.streakQuestion(run.slice(0,5)).options[page.streakQuestion(run.slice(0,5)).correct].name, '游走更多');
    const same = run.map(r=>({...r,lane:'中路'}));
    assert.equal(page.streakQuestion(same), undefined);
    assert.equal(page.streakQuestion([...run,{name:'绿'}]), undefined);
    assert.equal(page.streakQuestion(same.slice(0,3)), undefined);
    page.S = {guesses:{6:0},feedback:{key:6}};
    assert.match(page.verdictText(q[6]), /答错了.*正确答案是一样多/);
    page.S.guesses[6] = 2;
    assert.match(page.verdictText(q[6]), /答对了.*一样多/);
    rows[1] = {...rows[0],name:'蓝'};
    assert.equal(page.reportQuestions(report)[3], undefined);
    rows[2].n = 9;
    assert.equal(page.reportQuestions(report)[7], undefined);
});

test('Average rating precedes hero stats and the in-place recap follows chapter order', () => {
    const page = script('quiz.js', {});
    const rows = [
        {name:'甲',n:50,w:37,score:8.199}, {name:'乙',n:35,w:20,score:9.348},
        {name:'丙',n:8,w:5,score:8.81}, {name:'丁',n:1,w:1,score:14},
    ];
    const chapters = [1,3,6];
    const report = {personal:chapters, shared:[],summary:{n:94}, sections:[
        {first:{name:'丙',choices:['甲','乙','丙']}},{rows},{},{rows:[]},{},{},
        {run:rows.map(r=>({...r,lane:'中路'}))},{rows:[]},{},{choice:[]},{games:[]},
    ]};
    const pool = page.reportQuestions(report);
    const sequence = page.chapterQuestions(pool, chapters);
    assert.deepEqual(Array.from(sequence[3]), ['heroScore']);
    assert.equal(sequence[6].length, 0);
    assert.equal(pool.heroScore.correct, 1);
    assert.match(pool.heroScore.detail, /场均评分 9\.35$/);
    const state = {mode:'quiz',answers:{}};
    page.markAnswer(state,pool,2,1);
    assert.equal(page.quizAnswers(state,pool,chapters,sequence).length,0);
    page.markAnswer(state,pool,0,'heroScore');
    const answers = page.quizAnswers(state,pool,chapters,sequence);
    assert.deepEqual(Array.from(answers,x=>[x.answer,x.right]),[['丙',true],['乙',false]]);
    assert.match(answers[1].title,/谁的场均评分最高/);
    assert.equal(page.quizAnswers({...state,mode:'direct'},pool,chapters,sequence).length,0);
    rows[2].n = 12;
    assert.deepEqual(Array.from(page.chapterQuestions(page.reportQuestions(report), chapters)[3]), ['heroScore',3]);
    rows[2].score = 9.349;
    assert.equal(page.reportQuestions(report).heroScore, undefined, 'visible tie');
    rows[2].score = null;
    assert.equal(page.reportQuestions(report).heroScore, undefined, 'missing rating');
    rows[2].score = 8.81;
    assert.equal(page.reportQuestions({...report,personal:[1,6]}).heroScore, undefined);
});

test('A curved horizontal swipe, a jittery button tap and a deliberate turn stay distinct', () => {
    const page = script('gestures.js', {});
    const pan = {};
    page.trackAxis(pan, -21, 6);
    assert.equal(page.finishGesture(pan, -53, 130), 'pan');
    assert.equal(page.finishGesture(pan, -8, 133), 'cancel');
    assert.equal(page.finishGesture(pan, -1, 0, true), 'cancel');
    assert.equal(page.finishGesture({}, 41, 58), 'cancel');
    assert.equal(page.finishGesture({}, 12, -62), 'cancel');
    assert.equal(page.finishGesture({}, 12, -93), 'turn');
    assert.equal(page.finishGesture({}, 40, 127), 'cancel');
    const curl = {};
    page.trackAxis(curl, 8, 18);
    assert.equal(page.finishGesture(curl, 5, -150), 'cancel');
    const hook = {};
    page.trackAxis(hook, 1, 11);
    page.trackAxis(hook, 24, 28);
    assert.equal(page.finishGesture(hook, 1, 144), 'cancel');
    assert.equal(page.finishGesture({}, 8, -10, true), 'tap');
    assert.equal(page.finishGesture({}, 8, -10, false), 'cancel');
    assert.equal(page.finishGesture({}, 3, -4), 'tap');
    const wheel = {};
    const send = (x, y, at, opts = {}) => page.wheelGesture(wheel, {deltaX:x,deltaY:y,...opts}, at);
    assert.equal(send(18, -5, 0), null);
    assert.equal(send(28, -52, 8).kind, 'pan');
    assert.equal(send(0, -68, 94), null);
    assert.equal(send(0, -68, 185), null);
    assert.equal(send(0, 3, 520, {deltaMode:1}).kind, 'turn');
    assert.equal(send(0, 100, 545), null);
    assert.equal(send(0, -50, 910, {shiftKey:true}).kind, 'pan');
    assert.equal(send(1, 28, 1300), null);
    assert.equal(send(26, 14, 1320), null);
    assert.equal(send(1, 118, 1340), null);
    assert.equal(send(0, 84, 1680).kind, 'turn');
    assert.equal(send(0, 84, 1810), null);
});

test('A sideways drag over a toolbar button cannot turn a page via a synthesized click', () => {
    const listeners = {}, page = script('gestures.js', {performance:{now:()=>400}});
    page.protectControls({addEventListener(type, listener){ listeners[type]=listener; }});
    const target = {closest(){ return target; }};
    const press = {target, pointerId:3, clientX:20, clientY:30};
    let blocked = false;
    const click = {target, detail:1, preventDefault(){}, stopImmediatePropagation(){blocked=true;}};
    listeners.pointerdown(press);
    listeners.pointermove({...press, clientX:65});
    listeners.pointerup({...press, clientX:21});
    listeners.click(click);
    assert.ok(blocked);
    blocked = false;
    listeners.pointerdown(press);
    listeners.pointerup({...press, clientY:32});
    listeners.click(click);
    assert.ok(!blocked);
    listeners.pointerdown(press);
    listeners.pointercancel(press);
    listeners.click({...click, detail:0});
    assert.ok(!blocked);
});

test('A handled tap cannot activate the next hero, dialog row or new chapter button a second time', () => {
    const listeners = {};
    let now = 50, blocked = 0;
    const page = script('gestures.js', {performance:{now:()=>now}});
    const handled = page.guardCanvasClicks({
        addEventListener(type, listener, capture) {
            assert.equal(capture, true);
            listeners[type] = listener;
        },
    });
    const click = detail => listeners.click({
        detail, preventDefault() {}, stopImmediatePropagation() { blocked++; },
    });
    handled();
    click(1);
    click(1);
    assert.equal(blocked, 1);
    handled();
    click(0);
    assert.equal(blocked, 2, 'some webviews omit click detail');
    for (const type of ['pointerdown', 'keydown']) {
        handled();
        listeners[type]();
        click(1);
    }
    handled();
    now += 700;
    click(1);
    assert.equal(blocked, 2, 'independent rapid taps, keyboard and later clicks still work');
});

test('A mode count opens the filtered list, keeps its other tabs and never selects a round on its own', () => {
    const elements = {};
    const element = () => ({
        children: [], append(...items) { this.children.push(...items); },
        replaceChildren(...items) { this.children = items; },
        setAttribute(key, value) { this[key] = value; },
        remove() {}, showModal() { this.open = true; },
    });
    const $ = key => elements[key] ??= element();
    const page = script('matches.js', {
        $, S:{}, document:{createElement:element}, waiting:()=>false,
        makeButton:(title, click)=>({...element(), title, click}), ratio:()=>'', matchArt:{}, files:{},
        two:n=>String(n).padStart(2,'0'),
    });
    page.book = page.makeBook({
        mode:['排位赛五排','巅峰赛'], hero:['甲','乙'], lane:['打野','中路'], mate:['队友'],
        games:Array.from({length:69}, (_, i)=>[
            '07.20 '+String(10+Math.floor(i/60))+':'+String(i%60).padStart(2,'0'),
            i<63?0:1, 880, 1, i===0?1:0, i<5?0:1, 1, 9, 0, 3, i<68?[[0,1]]:[], 155,
        ]),
    });
    page.openBattle = () => assert.fail('unrequested detail');
    page.openRounds({mate:'队友'}, '排位赛五排');
    assert.ok($('matchList').open);
    const count = () => $('matchResults').children[0].children[0].children.map(item=>item.textContent??item).join('');
    assert.match(count(), /^63 局/);
    assert.equal($('matchModes').children[1]['aria-pressed'], 'true');
    $('matchModes').children[0].click();
    assert.match(count(), /^68 局/);
    page.openRounds({lane:'打野'}, '排位赛五排');
    assert.match(count(), /^5 局/);
    page.openRounds({hero:'乙'});
    assert.match(count(), /^1 局/);
    assert.equal(page.book.select({streak:['07.20 10:59','07.20 11:02']}).length, 4);
});

test('Match list intersects teammate, partner hero, lane, month and midnight', () => {
    const m = script('matches.js', {});
    const b = m.makeBook({
        mode:['排位赛五排','巅峰赛'],hero:['甲','乙','丙'], mate:['同伴'], lane:['打野','中路'],
        games:[
            ['07.20 00:11',0,880,1,0,0,1,9,0,3,[[0,1]],155],
            ['07.21 00:22',1,890,0,1,1,0,0,4,1,[],null],
            ['08.22 15:18',0,780,1,0,0,0,6,4,7,[[0,2]],null],
        ],
    });
    const scope = {hero:'甲',lane:'打野',mate:'同伴',partnerHero:'乙',month:7,hour:0};
    const [game] = b.select(scope);
    assert.equal(game.mode, '排位赛五排');
    assert.equal(game.me.kills,9);
    assert.equal(game.me.deaths,0);
    assert.equal(game.me.assists,3);
    assert.equal(b.at.get(game.time), game);
    assert.equal(b.select({hour:0}).length, 2);
    assert.equal(b.select({...scope, month:8}).length, 0);
    assert.equal(b.select({mate:'同伴',partnerHero:'丙'}).length, 1);
    assert.equal(m.makeBook().all.length, 0);
});

test('Team quizzes compare distinct extremes with enough shared games and opponent samples', () => {
    const page = script('quiz.js', {});
    const mates = ['绿','蓝','紫','青','黄','红'].map((name, i) => ({
        name, icon:String(i), n:[20,11,20,16,9,1][i], w:[15,4,4,8,9,0][i], days:7,
    }));
    const report = {
        summary:{n:82}, personal:[1], shared:[5,8,11,12],
        sections:[{}, {rows:[],choices:[]}, {}, {rows:mates}, {}, {}, {run:[]}, {rows:[]}, {}, {choice:[]}, {games:[]}],
    };
    const opponents = new Map(mates.map((p, i) => [p.name, {
        mean:[11,17,22,7,43,1][i],n:[15,10,16,12,9,1][i],
    }]));
    const q = page.reportQuestions(report,opponents);
    const order = page.chapterQuestions(q,[5,8,11,12]);
    assert.deepEqual(Array.from(order[5]), ['winsHigh','winsLow']);
    assert.deepEqual(Array.from(order[11]), ['rivalHigh','rivalLow']);
    assert.ok(!order[8].length && !order[12].length);
    for (const [key,name] of Object.entries({winsHigh:'绿',winsLow:'紫',rivalHigh:'紫',rivalLow:'青'})) {
        const obj = q[key];
        assert.equal(obj.options[obj.correct].name, name);
        assert.equal(new Set(obj.options.map(p=>p.name)).size, 3);
        assert(obj.options.every(p=>p.sample >= 10));
        if (key.startsWith('rival')) assert.match(obj.title, /对手的平均底蕴/);
    }
    const state = {mode:'quiz',page:5,answers:{}};
    page.markAnswer(state,q,q.winsHigh.correct,'winsHigh');
    page.markAnswer(state,q,(q.winsHigh.correct+1)%3,'winsHigh');
    page.markAnswer(state,q,q.winsLow.correct,'winsLow');
    assert.equal(page.quizResult(state.answers).right,2);
    assert.equal(page.quizCaption(state,q),'');
    // Visible ties are never settled by storage order or by unshown decimals.
    mates[3].w=12;
    opponents.get('蓝').mean=22.001;
    const tied=page.reportQuestions(report,opponents);
    assert.ok(!tied.winsHigh && !tied.rivalHigh && tied.winsLow && tied.rivalLow);
    opponents.delete('青');
    opponents.delete('紫');
    const thin=page.reportQuestions(report,opponents);
    assert.ok(!thin.rivalHigh && !thin.rivalLow);
});

test('Carry questions use counts from the correct side of a win or loss before teammate stats', () => {
    const page = script('quiz.js',{});
    const mates = ['甲','乙','丙','丁'].map((name,i)=>({
        name,n:8,w:4,days:4,carryWins:[1,3,0,2][i],carryLosses:[4,1,0,3][i],
    }));
    const report = {
        summary:{n:32},personal:[],shared:[5,12],
        sections:[{},{rows:[]},{},{rows:mates},{},{},{run:[]},{rows:[]},{},{choice:[]},{games:[]}],
    };
    const pool = page.reportQuestions(report);
    const sequence = page.chapterQuestions(pool,[5,12]);
    assert.deepEqual(Array.from(sequence[5]),['carryWins','carryLosses']);
    assert.equal(sequence[12].length,0);
    for (const [key,answer,count] of [['carryWins','乙',3],['carryLosses','甲',4]]) {
        const q = pool[key];
        assert.equal(q.options[q.correct].name,answer);
        assert.equal(q.options[q.correct].value,count);
        assert.equal(new Set(q.options.map(x=>x.name)).size,3);
        assert.match(q.title,/你被谁/);
    }
    assert.match(pool.carryWins.hint,/队友评分全队第一，你排第四或第五/);
    assert.match(pool.carryLosses.hint,/你评分全队第一，队友排第四或第五/);
    mates[0].carryWins = 3;
    assert.equal(page.reportQuestions(report).carryWins,undefined);
    mates.forEach(m=>m.carryLosses=0);
    assert.equal(page.reportQuestions(report).carryLosses,undefined);
});

test('Missing or invalid opponent power never enters the teammate mean', () => {
    const m = script('matches.js',{});
    const b = m.makeBook({
        mode:['排位赛'],hero:['甲','乙'],lane:[],mate:['搭档'],
        games:[31,21,0,null,-3].map((power,i)=>
            ['03.01 10:0'+i,0,800,1,0,null,0,2,1,3,[[0,1]],power]),
    });
    assert.equal(b.opponents.get('搭档').n,2);
    assert.equal(b.opponents.get('搭档').mean,26);
});

test('Only annual windows post a report-bound action, and no ordinary credentials are forwarded', async () => {
    const calls = [];
    const page = script('../battle_helpers.js', {
        fetch: (url, options) => calls.push({url, ...options}),
    });
    const game = '-9223372036854775806';
    const params = new URLSearchParams({gameSeq:game, key:'ordinary', Special:'true', targetRoleId:'314'});
    const row = {annualScope:{key:'public', at:'07080939', view:'71'}};
    await page.battleRequest('share', params, row);
    assert.equal(calls[0].method, 'GET');
    assert.equal(calls[0].url, '/share-battle?' + params);
    vm.runInContext("annualBattleScope = {key:'public', at:'07080939'}", page);
    await page.battleRequest('analyze', params);
    assert.equal(calls[1].method, 'POST');
    assert.equal(calls[1].url, 'battle/analyze');
    assert.equal(calls[1].headers['X-Annual-Action'], '1');
    assert.deepEqual(JSON.parse(calls[1].body), {key:'public',at:'07080939',game});
    await page.battleRequest('like', params, row);
    assert.deepEqual(JSON.parse(calls[2].body), {...row.annualScope,game});
    assert.throws(()=>page.battleRequest('share', params, {}));
    assert.equal(calls.length, 3);
});

test('annual share captures the displayed selection once, never private chat or user-provided media', async () => {
    const sent = [], notice = {}, button = {disabled:false,setAttribute(){},removeAttribute(){}};
    let done;
    const state = {
        page:12, pick:4, bookDetail:true, mode:'quiz', answers:{2:true},
        feedback:null, revealed:[], guesses:{1:2,score:1,days:-1},
    };
    const scope = script('share.js',{
        $:id=>id==='sharePage'?button:notice, S:state, order:[1,3,5,12],
        questionOrder:{1:[1],3:['score'],5:['days'],12:[]},
        online:true, prepared:true, captureState:null, idle:()=>false, shareEdition:'a'.repeat(24),
        queryAuth:()=>'Annual authorized', soundOn:false, clearTimeout(){},setTimeout(){},AbortController,
        chat:'private',files:{avatar:'private'},location:{hash:'#private'},
        fetch:(url,init)=>{sent.push({url,init});return new Promise(resolve=>{done=resolve;});},
    });
    assert.equal(sent.length,0);
    const job=scope.sharePage();
    state.pick=18;
    await scope.sharePage();
    assert.equal(sent.length,1);
    const {url,init}=sent[0];
    assert.equal(url,'share');
    assert.equal(init.method,'POST');
    assert.equal(init.headers.Authorization,'Annual authorized');
    assert.equal(init.headers['X-Annual-Action'],'1');
    assert.deepEqual(JSON.parse(init.body),{
        edition:'a'.repeat(24),page:12,pick:4,mode:'quiz',answers:[2,1],feedback:'',
        detail:true,uncovered:false,emphasis:false,sound:false
    });
    done({ok:true,status:202});
    await job;
    assert.match(notice.textContent,/已提交/);
    assert.equal(button.disabled,false);
    state.feedback={review:true};
    assert.equal(scope.shareSelection().feedback,'recap');
    scope.fetch=async()=>({ok:false,status:429});
    await scope.sharePage();
    assert.match(notice.textContent,/太快/);
    assert.equal(button.disabled,false);
    scope.fetch=async()=>{throw Error('lost response')};
    await scope.sharePage();
    assert.match(notice.textContent,/未能确认/);
    assert.equal(button.disabled,false);
});

test('The guide appears once, leaves deep links alone and can reopen without changing the chapter', () => {
    const memory = new Map();
    function visit(hash = '') {
        const rect = {left: 100, top: 12, width: 320, height: 40};
        const control = () => ({
            style: {setProperty() {}}, getBoundingClientRect: () => rect,
            close() {this.open = false;}, showModal() {this.open = true;},
            open: false, clientHeight: 800, focus() {}, addEventListener() {}, toggleAttribute() {},
        });
        const tools = ['ask', 'sharePage', 'sound'];
        const nodes = Object.fromEntries([...tools, 'guide', 'guideBody', 'guideFocus',
            'guideDone', 'guideOpen', 'guideAgain', 'menu'].map(id => [id, control()]));
        nodes.guideTools = {children: tools.map(tool => ({...control(), dataset: {tool}}))};
        nodes.guideReading = {firstElementChild: {}};
        const S = {page: 0, pick: 4, answers: {1: 0}};
        script('guide.js', {
            $: id => nodes[id], S, captureState: null, shortLink: true, canOpenAI: true, online: true,
            location: {hash}, book: {all: [{}]}, document: {}, window: {addEventListener() {}},
            world: {querySelector: control, setAttribute() {}}, idle: () => false,
            localStorage: {getItem: k => memory.get(k), setItem: (k, v) => memory.set(k, v)},
        }).setupGuide();
        return {nodes, S};
    }
    for (const hash of ['#view.selection', '#round.01011345', '#ask.3.0.1']) {
        assert.equal(visit(hash).nodes.guide.open, false);
    }
    assert.equal(memory.size, 0);
    const {nodes, S} = visit();
    assert(nodes.guide.open);
    nodes.guideDone.onclick();
    assert(!nodes.guide.open);
    assert(!visit().nodes.guide.open);
    nodes.guideOpen.onclick();
    assert(nodes.guide.open);
    nodes.guideDone.onclick();
    S.page = 12;
    nodes.menu.open = true;
    nodes.guideAgain.onclick();
    assert(!nodes.menu.open && nodes.guide.open);
    assert.deepEqual(S, {page: 12, pick: 4, answers: {1: 0}});
});
