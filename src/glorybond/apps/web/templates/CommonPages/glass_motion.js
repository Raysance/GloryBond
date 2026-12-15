// Keep the existing spacing/easing, but lay out the page only at the endpoints.
// The short transform animation is released on completion, including interruption.
function createGlassTopSpacing(selector, property, duration = 240) {
    let frame = null;
    let observer = null;
    let animation = null;
    let lastSpace = null;
    let lastWidth = null;

    function measure() {
        frame = null;
        const bar = document.querySelector(selector);
        const container = document.querySelector('.container');
        if (!bar || !container) return;
        const rect = bar.getBoundingClientRect();
        const width = window.innerWidth;
        const space = Math.ceil(rect.top + rect.height + (width <= 768 ? 14 : 18));
        const resized = lastWidth !== width;
        lastWidth = width;
        if (space === lastSpace) return;

        // Read the currently displayed position before cancelling an interrupted
        // animation. Reading again after the write also accounts for scroll anchoring.
        const previousTop = container.getBoundingClientRect().top
            + parseFloat(window.getComputedStyle(container).paddingTop);
        animation?.cancel();
        animation = null;
        // Scope invalidation to the content instead of every glass control on the page.
        container.style.setProperty(property, `${space}px`);
        const nextTop = container.getBoundingClientRect().top + space;
        const offset = previousTop - nextTop;
        if (lastSpace !== null && !resized && Math.abs(offset) > 0.5
                && !document.hidden && typeof container.animate === 'function'
                && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            const current = container.animate([
                {transform: `translateY(${offset}px)`},
                {transform: 'translateY(0)'}
            ], {duration, easing: 'ease'});
            animation = current;
            current.finished.then(() => {
                if (animation === current) animation = null;
            }, () => {});
        }
        lastSpace = space;
    }

    function update() {
        if (frame === null) frame = requestAnimationFrame(measure);
    }

    // Returning to an asynchronously rebuilt list is an initial layout, not a toggle.
    update.reset = () => {
        lastSpace = null;
        update();
    };

    update.observe = () => {
        const bar = document.querySelector(selector);
        if (!bar) return;
        observer?.disconnect();
        if ('ResizeObserver' in window) {
            observer = new ResizeObserver(update);
            observer.observe(bar);
        }
        window.addEventListener('resize', update, {passive: true});
        update();
    };
    window.addEventListener('pagehide', () => {
        if (frame !== null) cancelAnimationFrame(frame);
        frame = null;
        animation?.cancel();
        animation = null;
    });
    window.addEventListener('pageshow', update);
    return update;
}
