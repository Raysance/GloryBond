// Only create cards as the reader reaches the end of the current batch.
const battleListPagers = new WeakMap();
function openBattleDetail(url, event, card, battle, filters) {
    if (event?.ctrlKey || event?.metaKey) return !!window.open(url, '_blank');
    if (card) {
        const cards = card.parentElement.getElementsByClassName('battle-item');
        rememberListPosition(card, {
            ...filters, game: String(battle.gameSeq), role: String(battle.roleId ?? ''),
            index: Array.prototype.indexOf.call(cards, card), count: cards.length,
            panel: document.querySelector('#mapFilterToggle.expanded, #dateFilterToggle.expanded, #heroStatsToggle.expanded')?.id,
        });
    }
    window.location.assign(url);
    return true;
}

function restoreBattleControls(toggleMeta, updateSpacing) {
    if (!battleListReturn) return;
    if (battleListReturn.collapsed) toggleMeta();
    const panel = battleListReturn.panel;
    if (['mapFilterToggle', 'dateFilterToggle', 'heroStatsToggle'].includes(panel)) {
        document.getElementById(panel)?.click();
    }
    updateSpacing.reset();
}

function mountBattleListPager(container, renderBatch, battles) {
    battleListPagers.get(container)?.();
    let active = true;
    let observer = null;
    let pendingLoad = null;
    let scrollFrame = null;
    const useIdle = 'requestIdleCallback' in window && 'cancelIdleCallback' in window;
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'battle-load-more';
    more.textContent = '加载更多';
    more.style.cssText = 'display:block;margin:16px auto;padding:10px 24px;border:1px solid #b7cce2;border-radius:18px;background:#fff;color:#456889;cursor:pointer';
    function dispose() {
        active = false;
        cancelPendingLoad();
        if (scrollFrame !== null) cancelAnimationFrame(scrollFrame);
        scrollFrame = null;
        observer?.disconnect();
        window.removeEventListener('scroll', scheduleBottomCheck);
        window.removeEventListener('resize', scheduleBottomCheck);
        more.remove();
    }
    function cancelPendingLoad() {
        if (pendingLoad === null) return;
        if (useIdle) window.cancelIdleCallback(pendingLoad);
        else clearTimeout(pendingLoad);
        pendingLoad = null;
    }
    function loadMore() {
        if (!active) return;
        cancelPendingLoad();
        observer?.unobserve(more);
        more.remove();
        if (renderBatch(10)) {
            container.appendChild(more);
            // Observe afresh even when a short batch leaves the button in range.
            if (observer) observer.observe(more);
            else scheduleBottomCheck();
        } else dispose();
    }
    function scheduleLoad() {
        if (!active || pendingLoad !== null) return;
        const run = () => { pendingLoad = null; loadMore(); };
        pendingLoad = useIdle
            ? window.requestIdleCallback(run, {timeout: 120})
            : setTimeout(run, 0);
    }
    function checkBottom() {
        scrollFrame = null;
        if (active && more.getBoundingClientRect().top <= window.innerHeight + 480) scheduleLoad();
    }
    function scheduleBottomCheck() {
        if (active && scrollFrame === null) scrollFrame = requestAnimationFrame(checkBottom);
    }
    battleListPagers.set(container, dispose);
    let firstBatch = 20;
    let index = -1;
    if (battles && battleListReturn) {
        const saved = battleListReturn;
        const matches = row => row && String(row.gameSeq) === saved.game && String(row.roleId ?? '') === saved.role;
        index = matches(battles[saved.index]) ? saved.index : battles.findIndex(matches);
        firstBatch = Math.min(battles.length, Math.max(20, saved.count, index + 1));
    }
    const hasMore = renderBatch(firstBatch);
    if (battles && battleListReturn) restoreListPosition(container.children[index]);
    if (!hasMore) { dispose(); return; }
    container.appendChild(more);
    more.addEventListener('click', loadMore);
    if ('IntersectionObserver' in window) {
        observer = new IntersectionObserver(entries => {
            if (entries.some(entry => entry.isIntersecting)) scheduleLoad();
        }, {rootMargin: '0px 0px 480px 0px'});
        observer.observe(more);
    } else {
        window.addEventListener('scroll', scheduleBottomCheck, {passive: true});
        window.addEventListener('resize', scheduleBottomCheck, {passive: true});
        scheduleBottomCheck();
    }
}
