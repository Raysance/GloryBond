// Keep exact identifiers when reading legacy JSON containing signed int64 IDs.
function parseBattlePayload(text) {
    const exact = value => JSON.parse(value.replace(/"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g, token => {
        if (/^-?\d+$/.test(token) && !Number.isSafeInteger(Number(token))) return JSON.stringify(token);
        return token;
    }));
    const result = exact(text);
    return typeof result === 'string' ? exact(result) : result;
}

function battleProfileRole(profile) {
    const roles = Array.isArray(profile?.roleList) ? profile.roleList.filter(role => role && typeof role === 'object') : [];
    const targetId = String(profile?.targetRoleId ?? '').trim();
    if (targetId) {
        return roles.find(role => String(role.roleId ?? '').trim() === targetId) || null;
    }
    return roles.length === 1 ? roles[0] : null;
}

function showHiddenRoleProfile(profile, cardId, summaryId) {
    const card = document.getElementById(cardId);
    const role = battleProfileRole(profile);
    const label = value => typeof value === 'string' ? value.trim() : '';
    const name = label(role?.roleName);
    const rank = label(role?.roleJobName);
    const area = [label(role?.areaName), label(role?.serverName)].filter(Boolean);
    const level = Number(role?.gameLevel);
    const details = [...new Set(area)];
    if (Number.isSafeInteger(level) && level > 0) details.push(`等级 ${level}`);
    const avatar = label(role?.roleIcon);
    const hasAvatar = /^https?:\/\//i.test(avatar);
    card.style.display = name || rank || details.length || hasAvatar ? '' : 'none';
    document.getElementById(summaryId).textContent = name || '玩家资料';
    document.getElementById('playerName').textContent = name;
    const title = document.getElementById('playerTitle');
    title.textContent = rank;
    title.style.display = rank ? '' : 'none';
    const info = document.getElementById('publicRoleDetails');
    info.textContent = details.join(' · ');
    info.hidden = details.length === 0;
    const image = document.getElementById('playerAvatar');
    image.style.display = hasAvatar ? 'block' : 'none';
    if (hasAvatar) image.src = avatar;
}

function battleGrade(battle) {
    if (battle.gradeMissing || battle.GradeMissing) return null;
    const value = battle.gradeGame ?? battle.GameGrade;
    if (value == null || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
}

function battleGradeLabel(battle) {
    const value = battleGrade(battle);
    return value == null ? '—' : (/^\d+\.\d$/.test(battle.gradeDisplay || '') ? battle.gradeDisplay : value.toFixed(1));
}

function battleSelectedSkillsHtml(records) {
    const skills = records.selectedSkills || [];
    if (!skills.length) return '';
    return '<div class="resonance-skills" aria-label="共鸣技能">' + skills.map(skill => {
        const name = battleText(skill.skillName || '—');
        const hero = battleText(skill.sourceHeroName || '');
        const description = String(skill.description || '').replace(/<[^>]*>/g, '');
        const title = battleText([skill.sourceHeroName, description].filter(Boolean).join(' · ') || skill.skillName || '—');
        const icon = /^https:\/\//.test(skill.sourceHeroIcon || '')
            ? `<img src="${battleText(skill.sourceHeroIcon)}" alt="${hero}" loading="lazy" decoding="async" onerror="this.style.display='none'">` : '';
        return `<span class="resonance-skill" title="${title}">${icon}<span>${name}</span></span>`;
    }).join('') + '</div>';
}

function battleShareParams(data, route) {
    const battle = data.battle || {};
    const head = data.head || {};
    return new URLSearchParams({
        gameSeq: route.gameSeq || data.gameSeq || battle.gameSeq || head.gameSeq || '',
        targetRoleId: route.targetRoleId || head.roleId || '',
        gameSvr: route.gameSvr || battle.gameSvrId || '',
        relaySvr: route.relaySvr || battle.relaySvrId || '',
        battleType: route.battleType || battle.pvpType || 0,
        key: route.key || ''
    });
}

function battleAverageGrade(battles) {
    const values = battles.map(battleGrade).filter(value => value != null);
    return values.length ? (values.reduce((sum, value) => sum + value, 0) / values.length).toFixed(1) : '—';
}

function battleNumberLabel(value) {
    return value == null ? '—' : String(value);
}

function battleShareLabel(players, player, field) {
    const values = players.map(role => role.battleStats?.[field]);
    const own = player.battleStats?.[field];
    if (own == null || values.some(value => value == null)) return '—';
    const total = values.reduce((sum, value) => sum + Number(value), 0);
    return (total > 0 ? Math.round(Number(own) / total * 100) : 0) + '%';
}

function battleText(value) {
    return String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}

function battleDetailUrl(player, game, key) {
    const params = game.Params || {};
    const gameSeq = String(params.gameseq || game.GameSeq || game.gameSeq || '');
    const role = player && (player.roleid || player.roleId || player.RoleId || player.targetRoleId);
    if (!/^-?\d+$/.test(gameSeq) || !role) return '';
    const gameSvr = params.gameSvrId || game.gameSvrId || '';
    const relaySvr = params.relaySvrId || game.relaySvrId || '';
    const battleType = params.pvptype || game.pvpType || game.MapType || 0;
    if (!gameSeq.startsWith('-') && (!gameSvr || !relaySvr || !battleType)) return '';
    return '/jump-battle?' + new URLSearchParams({gameSeq, targetRoleId: String(role),
        gameSvr: String(gameSvr), relaySvr: String(relaySvr), battleType: String(battleType), key});
}
function battleListRoleId(battle, profile) {
    return String(Object.hasOwn(battle, 'roleId') ? (battle.roleId ?? '') : (profile?.targetRoleId ?? ''));
}

function battleListWinRate(battles) {
    const known = battles.filter(battle => battle.gameresult === 1 || battle.gameresult === 2);
    return known.length ? (known.filter(battle => battle.gameresult === 1).length / known.length * 100).toFixed(1) + '%' : '—';
}

// Only a server-rendered annual page opts in. A row in an ordinary list cannot grant it.
let annualBattleScope = null;

function battleRequest(operation, params, row) {
    const headers = {'Content-Type': 'application/json'};
    if (!annualBattleScope) {
        return fetch('/' + operation + '-battle?' + params.toString(), {method: 'GET', headers});
    }
    const scope = row ? row.annualScope : annualBattleScope;
    if (!scope?.key || !scope.at) throw new Error('战局信息不完整');
    return fetch('/annual/battle/' + operation, {
        method: 'POST',
        headers: {...headers, 'X-Annual-Action': '1'},
        body: JSON.stringify({...scope, game: params.get('gameSeq')}),
    });
}
