const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const base = path.join(__dirname, '../../src/glorybond/apps/web/templates/CommonPages');
const source = fs.readFileSync(path.join(base, 'BattleQuery.html'), 'utf8');
const click = source.match(/        function handleBattleCardClick\([^\n]*\) \{[\s\S]*?\n        \}/)[0];
const urls = [], tabs = [], messages = [];
const scope = vm.createContext({URLSearchParams, console: {log() {}, error() {}},
    window: {location: {assign: url => urls.push(url)}, open: (url, target) => {tabs.push([url, target]); return {};}},
    currentMapFilter: '全部', showTodayOnly: false, setTimeout() {},
    showModalLinkLoading() {}, hideModalLinkLoading() {}, showToast: text => messages.push(text)});
vm.runInContext(fs.readFileSync(path.join(base, 'battle_list_pager.js'), 'utf8'), scope);
vm.runInContext(fs.readFileSync(path.join(base, 'battle_helpers.js'), 'utf8') + '\n' + click, scope);
scope.handleBattleCardClick({gameSeq: '9223372036854775806', roleId: '202', pvpType: 5}, {targetRoleId: '101'});
const first = new URL(urls[0], 'https://example.com');
assert.equal(first.searchParams.get('targetRoleId'), '202');
assert.equal(first.searchParams.get('gameSeq'), '9223372036854775806');
for (const event of [{ctrlKey: true}, {metaKey: true}]) {
    scope.handleBattleCardClick({gameSeq: '9223372036854775806', roleId: '202', pvpType: 5},
        {targetRoleId: '101'}, null, event);
}
assert.deepEqual(tabs, [[urls[0], '_blank'], [urls[0], '_blank']]);
scope.handleBattleCardClick({gameSeq: '123', roleId: null, DetailAvailable: false}, {targetRoleId: '101'});
assert.equal(urls.length, 1);
assert.match(messages[0], /缺少/);
assert.equal(scope.battleListRoleId({roleId: null}, {targetRoleId: '101'}), '');
assert.equal(scope.battleListRoleId({}, {targetRoleId: '101'}), '101');
assert.equal(scope.battleListWinRate([{gameresult: 1}, {gameresult: 2}, {gameresult: null}]), '50.0%');
assert.equal(scope.battleListWinRate([{gameresult: null}]), '—');
console.log('AI battle lists: exact IDs, per-row perspective, missing detail and unknown results passed');
