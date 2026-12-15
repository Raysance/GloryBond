// Keep the return point on this history entry only. A newly opened list starts clean.
let battleListReturn = window.history.state?.battleListReturn;
let departingCard = null;
let restoreFrame = null;

function rememberListPosition(card, options) {
    if (!card) return;
    const position = {
        ...options, y: window.scrollY, top: card.getBoundingClientRect().top,
        collapsed: !!document.querySelector('.glass-meta-card.collapsed, #playerProfileCard.collapsed'),
    };
    try {
        window.history.replaceState({...window.history.state, battleListReturn: position}, '');
        departingCard = card;
    } catch {
        // Embedded browsers can restrict history writes. Keep native navigation usable.
    }
}

function cancelListRestore() {
    if (restoreFrame !== null) cancelAnimationFrame(restoreFrame);
    restoreFrame = null;
}

function restoreListPosition(card) {
    const position = battleListReturn;
    if (!position) return;
    battleListReturn = null;
    try {
        const {battleListReturn: used, ...rest} = window.history.state;
        window.history.replaceState(rest, '');
    } catch { /* Native history may be read-only. */ }

    // The fixed header measures on the next frame. Offscreen cards then replace
    // their intrinsic size estimates as they become visible.
    let remaining = 4;
    function align() {
        restoreFrame = null;
        if (card && !card.isConnected) return;
        const delta = card ? card.getBoundingClientRect().top - position.top : position.y - window.scrollY;
        if (Math.abs(delta) > 0.5) window.scrollBy(0, delta);
        if (--remaining) restoreFrame = requestAnimationFrame(align);
    }
    cancelListRestore();
    restoreFrame = requestAnimationFrame(align);
}

for (const event of ['wheel', 'touchstart', 'pointerdown', 'keydown', 'pagehide']) {
    window.addEventListener(event, cancelListRestore, {passive: true});
}
window.addEventListener('pageshow', event => {
    if (event.persisted && departingCard) {
        // The back/forward cache retained the actual DOM, including its filters.
        battleListReturn = window.history.state?.battleListReturn;
        restoreListPosition(departingCard);
        departingCard = null;
    }
});
