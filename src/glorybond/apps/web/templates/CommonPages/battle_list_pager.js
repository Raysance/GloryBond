// Only create cards as the reader reaches the end of the current batch.
const battleListPagers = new WeakMap();
function mountBattleListPager(container, renderBatch) {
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
    if (!renderBatch(20)) { dispose(); return; }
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
