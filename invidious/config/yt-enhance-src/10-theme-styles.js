  function injectStyles() {
    if (document.getElementById("yt-reco-md3-style")) return;
    const style = document.createElement("style");
    style.id = "yt-reco-md3-style";
    style.textContent = `
      /* =====================================================================
       * Kazumi-Grade Google Material Design 3 (Expressive / Multi-Block)
       * 100% Opaque Tonal Surfaces · Zero Frosted Glass · Concentric R-Corners
       * ===================================================================== */
      @font-face {
        font-family: "YTMaterialSymbols";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-outlined.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Outlined";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-outlined.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Rounded";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-rounded.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Sharp";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-sharp.woff2?v=1") format("woff2");
      }
      i:not([class*="fa-"]),
      i.notranslate {
        font-family: "YTMaterialSymbols", "Material Symbols Outlined", "Material Symbols Rounded", "Material Symbols Sharp" !important;
        font-style: normal !important;
        font-weight: 400 !important;
        font-feature-settings: "liga" 1 !important;
        -webkit-font-feature-settings: "liga" 1 !important;
        font-variant-ligatures: normal !important;
        text-transform: none !important;
        letter-spacing: normal !important;
        word-wrap: normal !important;
        white-space: nowrap !important;
        direction: ltr !important;
        -webkit-font-smoothing: antialiased !important;
        overflow: hidden !important;
      }

      :root {
        --yt-md3-ease: cubic-bezier(0.2, 0, 0, 1);
      }

      *, *::before, *::after {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        scrollbar-width: none !important;
      }

      /* Android Tablet / Learning Pad 60fps Lite Mode */
      html.yt-android-lite *,
      html.yt-android-lite *::before,
      html.yt-android-lite *::after {
        animation: none !important;
        transition: none !important;
        backdrop-filter: none !important;
        -webkit-backdrop-filter: none !important;
      }
      html.yt-android-lite nav#top-content,
      html.yt-android-lite nav.bottom,
      html.yt-android-lite nav#left-nav {
        transform: translateZ(0);
        will-change: transform;
      }
      html.yt-android-lite article:hover,
      html.yt-android-lite article:hover .thumbnail-image img {
        transform: none !important;
      }

      /* Responsive 5-6 Column Grid on Wide Screens / Zoomed-Out Views */
      @media (min-width: 960px) {
        .grid[role="navigation"] {
          display: grid !important;
          grid-template-columns: repeat(auto-fill, minmax(225px, 1fr)) !important;
          gap: 14px !important;
        }
        .grid[role="navigation"] > div {
          width: 100% !important;
          max-width: none !important;
          grid-column: span 1 / auto !important;
        }
      }

      body button#yt-mobile-grid-toggle { display: none !important; }
      html.phone-video-layout body button#yt-mobile-grid-toggle { display: inline-flex !important; }
      html.phone-video-layout #yt-reco-home-bar ~ .grid[role="navigation"] {
        display: grid !important;
        grid-template-columns: minmax(0, 1fr) !important;
      }
      html.phone-video-layout #yt-reco-home-bar.two-columns ~ .grid[role="navigation"] {
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
        gap: 10px !important;
      }
      html.phone-video-layout #yt-reco-home-bar ~ .grid[role="navigation"] > * {
        grid-column: span 1 !important;
        min-width: 0;
        max-width: 100%;
      }

      body.dark {
        color-scheme: dark;
        --surface-container-highest: #36343b !important;
        --surface-container-high: #2b2930 !important;
        --surface-container: #211f26 !important;
        --surface-container-low: #1d1b20 !important;
        --on-surface: #e6e1e5 !important;
        --on-surface-variant: #cac4d0 !important;
      }
      body.dark .surface-container-highest,
      body.dark button.surface-container-highest,
      body.dark a.button.surface-container-highest,
      body.dark button.yt-bulk-btn {
        background-color: #36343b !important;
        color: #e6e1e5 !important;
      }
      body.light {
        color-scheme: light;
      }

      /* Mobile Watch Page: compact h5 title + separated collapsible description & comments */
      @media (max-width: 768px) {
        main#main-content h5.no-margin,
        main#main-content h4.no-margin {
          font-size: 16.5px !important;
          line-height: 1.38 !important;
          font-weight: 600 !important;
          margin: 10px 0 6px !important;
          display: -webkit-box !important;
          -webkit-line-clamp: 2 !important;
          -webkit-box-orient: vertical !important;
          overflow: hidden !important;
          cursor: pointer !important;
        }
        main#main-content h5.no-margin.yt-title-expanded,
        main#main-content h4.no-margin.yt-title-expanded {
          display: block !important;
          -webkit-line-clamp: unset !important;
          overflow: visible !important;
        }
      }
      article:has(> details > summary#description),
      article:has(> details > summary#comment-section),
      article:has(> details > summary#chapter-section) {
        margin-top: 14px !important;
        margin-bottom: 14px !important;
        padding: 14px 16px !important;
        border-radius: 16px !important;
        background-color: var(--surface-container) !important;
      }
      article:has(> details > summary#description) .description {
        font-size: 13.5px !important;
        line-height: 1.55 !important;
        color: var(--on-surface-variant) !important;
      }
      .yt-desc-toggle-hint {
        display: inline-block;
        margin-left: 8px;
        padding: 2px 9px;
        border-radius: 9999px;
        font-size: 11.5px;
        font-weight: 600;
        background: var(--secondary-container);
        color: var(--on-secondary-container);
        vertical-align: middle;
      }
      button.yt-desc-collapse-btn {
        margin-top: 10px !important;
        padding: 6px 14px !important;
        border-radius: 9999px !important;
        font-size: 12.5px !important;
        font-weight: 600 !important;
        background: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        border: none !important;
        cursor: pointer !important;
      }
      .comment-info > p.no-margin.yt-comment-clamped {
        display: -webkit-box !important;
        -webkit-line-clamp: 4 !important;
        -webkit-box-orient: vertical !important;
        overflow: hidden !important;
      }
      .comment-info > p.no-margin.yt-comment-clamped.yt-comment-expanded {
        display: block !important;
        -webkit-line-clamp: unset !important;
        overflow: visible !important;
      }
      button.yt-comment-toggle-btn {
        display: inline-block !important;
        margin: 4px 0 6px !important;
        padding: 2px 0 !important;
        border: none !important;
        background: transparent !important;
        color: var(--primary) !important;
        font-size: 13px !important;
        font-weight: 600 !important;
        cursor: pointer !important;
        height: auto !important;
        min-height: 0 !important;
      }

      @media (display-mode: standalone) {
        nav#top-content, nav.top {
          padding-top: env(safe-area-inset-top, 0px) !important;
        }
        nav.bottom {
          padding-bottom: env(safe-area-inset-bottom, 0px) !important;
        }
      }

      [class*="blur"], [class*="blur"].light, .dark [class*="blur"], [class*="blur"].dark {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        background-color: var(--surface-container-high) !important;
        background-image: none !important;
      }

      .top-shadow, .bottom-shadow, .left-shadow, .right-shadow,
      .top-scrim, .bottom-scrim, .scrim, .tv-osd-top, .tv-osd-bottom {
        background-image: none !important;
        background: transparent !important;
      }

      .overlay, dialog::backdrop {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        background-color: transparent !important;
      }

      html, body, main#main-content {
        background-color: var(--surface) !important;
      }
      body.light {
        background-color: #fdf8fd !important;
        color: #1c1b1e !important;
        --background: #fffbff !important;
        --on-background: #1c1b1e !important;
        --surface: #fdf8fd !important;
        --surface-dim: #ddd8dd !important;
        --surface-bright: #fdf8fd !important;
        --surface-container-lowest: #ffffff !important;
        --surface-container-low: #f7f2f7 !important;
        --surface-container: #f2ecf1 !important;
        --surface-container-high: #ece6eb !important;
        --surface-container-highest: #e6e1e6 !important;
        --on-surface: #1c1b1e !important;
        --on-surface-variant: #49454e !important;
        --primary-container: #e9ddff !important;
        --on-primary-container: #22005d !important;
        --secondary-container: #e8def8 !important;
        --on-secondary-container: #1e192b !important;
        --tertiary-container: #ffd9e3 !important;
        --on-tertiary-container: #31101d !important;
      }
      body.dark {
        background-color: #141316 !important;
        color: #e6e1e5 !important;
        --background: #141316 !important;
        --on-background: #e6e1e5 !important;
        --surface: #141316 !important;
        --surface-dim: #141316 !important;
        --surface-bright: #3b383e !important;
        --surface-container-lowest: #0f0d11 !important;
        --surface-container-low: #1d1b20 !important;
        --surface-container: #211f26 !important;
        --surface-container-high: #2b2930 !important;
        --surface-container-highest: #36343b !important;
        --on-surface: #e6e1e5 !important;
        --on-surface-variant: #cac4d0 !important;
        --primary-container: #4f378b !important;
        --on-primary-container: #e9ddff !important;
        --secondary-container: #4a4458 !important;
        --on-secondary-container: #e8def8 !important;
        --tertiary-container: #633b48 !important;
        --on-tertiary-container: #ffd9e3 !important;
      }
      html:has(body.light) {
        background-color: #fdf8fd !important;
      }
      html:has(body.dark) {
        background-color: #141316 !important;
      }

      /* Top App Bar (Borderless Opaque Tonal Block) */
      nav#top-content, nav.top, header.fixed {
        background-color: var(--surface) !important;
        background-image: none !important;
        border: none !important;
        box-shadow: none !important;
      }
      nav#top-content .field, nav#top-content .search {
        background-color: var(--surface-container-high) !important;
        border-radius: 9999px !important;
        border: none !important;
        overflow: hidden !important;
        box-shadow: none !important;
      }
      nav#top-content .field > input, nav#top-content .search > input {
        background-color: transparent !important;
        border: none !important;
      }
      nav#top-content button, nav#top-content a.button {
        border-radius: 9999px !important;
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        box-shadow: none !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      nav#top-content button:hover, nav#top-content a.button:hover {
        background-color: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      nav#top-content button:active, nav#top-content a.button:active {
        transform: scale(0.93) !important;
        border-radius: 9999px !important;
      }

      /* Left Navigation Rail (Borderless Tonal Container, Uniform Full-Tile Highlight) */
      nav#left-nav, nav.left, nav.bottom {
        background-color: var(--surface-container-low) !important;
        border: none !important;
        box-shadow: none !important;
      }
      nav#left-nav:not(.max), nav.left:not(.max) {
        min-inline-size: 84px !important;
        padding: 8px 6px !important;
      }
      body nav#left-nav:not(.max) > a,
      body nav.left:not(.max) > a,
      body nav.bottom:not(.max) > a {
        width: 68px !important;
        min-width: 68px !important;
        min-height: 58px !important;
        padding: 8px 4px !important;
        margin: 3px auto !important;
        gap: 4px !important;
        border-radius: 16px !important;
        display: flex !important;
        flex-direction: column !important;
        align-items: center !important;
        justify-content: center !important;
        color: var(--on-surface-variant) !important;
        background-color: transparent !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      body nav#left-nav.max > a,
      body nav.left.max > a {
        border-radius: 9999px !important;
        padding: 0 16px !important;
        color: var(--on-surface-variant) !important;
        background-color: transparent !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      body nav.bottom {
        box-sizing: border-box;
        max-inline-size: 100%;
        min-inline-size: 0;
        flex-wrap: nowrap;
        justify-content: flex-start;
        gap: 0;
        padding-inline: max(2px, env(safe-area-inset-left, 0px)) max(2px, env(safe-area-inset-right, 0px));
      }
      body nav.bottom:is(.max, :not(.max)) > a {
        flex: 1 1 0;
        width: auto !important;
        min-width: 0 !important;
        margin-inline: 0 !important;
        padding-inline: 2px !important;
      }
      body nav.bottom > a > :is(div, span) {
        max-width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      body nav#left-nav > a > i,
      body nav.left > a > i,
      body nav.bottom > a > i {
        background: transparent !important;
        background-color: transparent !important;
        padding: 0 !important;
        margin: 0 !important;
        border-radius: 0 !important;
        width: 24px !important;
        max-width: 24px !important;
        height: 24px !important;
        font-size: 24px !important;
        line-height: 24px !important;
        color: inherit !important;
      }
      body nav#left-nav > a > i::after,
      body nav.left > a > i::after,
      body nav.bottom > a > i::after,
      body nav#left-nav > a::after,
      body nav.left > a::after,
      body nav.bottom > a::after {
        display: none !important;
        content: none !important;
      }
      body nav#left-nav:not(.max) > a > div,
      body nav#left-nav:not(.max) > a > span,
      body nav.left:not(.max) > a > div,
      body nav.left:not(.max) > a > span,
      body nav.bottom:not(.max) > a > div,
      body nav.bottom:not(.max) > a > span {
        font-size: 12px !important;
        line-height: 1.25 !important;
        white-space: nowrap !important;
        color: inherit !important;
      }
      body nav#left-nav > a:hover,
      body nav.left > a:hover,
      body nav.bottom > a:hover {
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
      }
      body nav#left-nav > a.active,
      body nav.left > a.active,
      body nav.bottom > a.active,
      body nav#left-nav:not(.max) > a.active,
      body nav.left:not(.max) > a.active,
      body nav.bottom:not(.max) > a.active {
        background-color: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        font-weight: 600 !important;
      }
      body nav#left-nav > a:active,
      body nav.left > a:active,
      body nav.bottom > a:active {
        transform: scale(0.94) !important;
      }

      /* Manage Subscriptions: avatar grid */
      html.yt-manage-grid .yt-manage-list {
        display: grid !important;
        grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)) !important;
        gap: 10px !important;
        align-items: start !important;
      }
      html.yt-manage-grid .yt-manage-list > article.svelte-fxy0m4 {
        width: auto !important;
        height: auto !important;
        min-height: 0 !important;
        margin: 0 !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav {
        display: flex !important;
        flex-direction: column !important;
        align-items: center !important;
        gap: 4px !important;
        padding: 8px 4px !important;
        height: auto !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav img.circle,
      html.yt-manage-grid article.svelte-fxy0m4 nav img[data-melt-avatar-image],
      html.yt-manage-grid article.svelte-fxy0m4 nav button[data-melt-avatar-fallback] {
        width: 56px !important;
        height: 56px !important;
        min-width: 56px !important;
        min-height: 56px !important;
        font-size: 22px !important;
        margin: 0 auto !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav a {
        max-width: 100% !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav h6 {
        font-size: 11px !important;
        line-height: 1.25 !important;
        text-align: center !important;
        white-space: normal !important;
        overflow: hidden !important;
        display: -webkit-box !important;
        -webkit-line-clamp: 2 !important;
        -webkit-box-orient: vertical !important;
        margin: 0 !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav .max {
        display: none !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav > button.surface-container-highest {
        font-size: 10px !important;
        height: 22px !important;
        min-height: 0 !important;
        padding: 0 6px !important;
        margin-top: 2px !important;
      }
      /* Kazumi MD3 Video Cards: Card(elevation: 0, clipBehavior: Clip.antiAlias) */
      article {
        background-color: var(--surface-container-low) !important;
        border-radius: 16px !important;
        overflow: visible !important;
        position: relative !important;
        border: none !important;
        box-shadow: none !important;
        transition: background-color 220ms var(--yt-md3-ease), transform 220ms var(--yt-md3-ease) !important;
      }
      article:hover {
        background-color: var(--surface-container-high) !important;
        transform: translateY(-2px);
      }
      article:has(menu.active),
      article:has(.yt-reco-menu),
      article:focus-within {
        z-index: 45 !important;
        transform: none !important;
      }
      article menu.active,
      article .thumbnail-details menu.active {
        z-index: 100 !important;
      }
      article .thumbnail-image {
        border-radius: 16px 16px 0 0 !important;
        overflow: hidden !important;
        background-color: var(--surface-container-highest) !important;
      }
      article .thumbnail-image:not(:has(.crop)) img {
        transition: transform 320ms var(--yt-md3-ease) !important;
      }
      article:hover .thumbnail-image:not(:has(.crop)) img {
        transform: scale(1.03);
      }
      /* Fix non-interactive black/grey box peeking beneath our top-right 3-dot button */
      .thumbnail-image button.chip {
        display: none !important;
      }
      .thumbnail-corner {
        background-color: #141316 !important;
        color: #f4eff4 !important;
        opacity: 1 !important;
        border-radius: 8px !important;
        padding: 2px 7px !important;
        font-weight: 600 !important;
        border: none !important;
      }
      article .thumbnail-details {
        position: relative !important;
        min-width: 0 !important;
        max-width: 100% !important;
      }
      article .thumbnail-details .use-flex-column {
        position: static !important;
      }
      article .thumbnail-details nav.align-end {
        position: static !important;
        display: flex !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 8px !important;
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
      }
      article .thumbnail-details nav.align-end > a {
        flex: 0 0 auto !important;
        flex-shrink: 0 !important;
      }
      article .thumbnail-details nav.align-end > .author-details,
      article .thumbnail-details .author-details {
        position: static !important;
        flex: 1 1 0% !important;
        min-width: 0 !important;
        max-width: 100% !important;
        overflow: hidden !important;
      }
      article .thumbnail-details .author-details nav {
        position: static !important;
        display: flex !important;
        align-items: center !important;
        flex-wrap: nowrap !important;
        gap: 4px !important;
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
      }
      article .thumbnail-details .author-details nav > div {
        flex: 1 1 0% !important;
        min-width: 0 !important;
        max-width: 100% !important;
        overflow: hidden !important;
      }
      article .thumbnail-details .author-details nav > div a,
      article .thumbnail-details .author-details nav > div p {
        display: block !important;
        max-width: 100% !important;
        white-space: nowrap !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
      }
      article .thumbnail-details button.transparent.circle {
        position: absolute !important;
        top: 2px !important;
        right: 10px !important;
        z-index: 4 !important;
        width: 24px !important;
        height: 24px !important;
        min-width: 24px !important;
        min-height: 24px !important;
        min-inline-size: 24px !important;
        padding: 0 !important;
        margin: 0 !important;
        flex: 0 0 auto !important;
        flex-shrink: 0 !important;
        border-radius: 9999px !important;
        transition: background-color 180ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      article .thumbnail-details button.transparent.circle i {
        font-size: 18px !important;
      }
      article .thumbnail-details button.transparent.circle:active {
        transform: scale(0.9) !important;
        border-radius: 9999px !important;
      }
      .use-flex-column:not(.tv-root) .thumbnail-details a.video-title {
        display: block;
        box-sizing: border-box !important;
        width: 100% !important;
        min-width: 0;
        flex: none;
        padding-right: 28px !important;
        min-block-size: 2.7em;
        max-block-size: 2.7em;
        block-size: 2.7em;
        line-height: 1.35;
        overflow: hidden;
        white-space: normal;
      }
      .use-flex-column:not(.tv-root) .thumbnail-details a.video-title > .bold {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        overflow: hidden;
        white-space: normal;
        word-break: normal;
        overflow-wrap: anywhere;
      }
      .yt-card-title-bubble {
        position: fixed;
        z-index: 10000;
        box-sizing: border-box;
        max-height: min(40vh, 320px);
        padding: 10px 12px;
        overflow: auto;
        overscroll-behavior: contain;
        border-radius: 16px;
        background: var(--surface-container-highest, #2b2930);
        color: var(--on-surface, #e6e1e5);
        box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
        font-size: 14px;
        font-weight: 500;
        line-height: 1.45;
        overflow-wrap: anywhere;
        user-select: text;
        transform-origin: top left;
      }
      .thumbnail-details .author-details .yt-card-time {
        font-size: clamp(11px, 9cqi, 13px);
        white-space: normal;
        overflow-wrap: normal;
        word-break: normal;
      }
      .thumbnail-details .author-details nav > div:has(> .yt-card-time) {
        min-width: 0;
        max-width: 100%;
      }
      /* Watch Page & Video Player: 100% Solid Opaque MD3 Surfaces */
      #player-container, .contain-video, .tv-contain-video, .player-placeholder {
        background-color: #000000 !important;
        border-radius: 16px !important;
        overflow: hidden !important;
        box-shadow: none !important;
        border: none !important;
      }
      #player-container video {
        opacity: 1 !important;
        visibility: visible !important;
        transform: translateZ(0);
      }
      #player-controls, #player-top-controls {
        background-color: var(--surface-container) !important;
        background-image: none !important;
        border: none !important;
        box-shadow: none !important;
      }
      #player-controls button, #player-top-controls button {
        border-radius: 9999px !important;
        transition: background-color 180ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      #player-controls button:active, #player-top-controls button:active {
        transform: scale(0.92) !important;
        border-radius: 9999px !important;
      }
      #player-top-controls .chip, #player-controls .chip, #mobile-time .chip {
        background-color: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
        border-radius: 9999px !important;
        border: none !important;
      }
      .player-slider {
        position: relative !important;
      }
      .player-slider .track {
        background: var(--surface-container-highest) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: auto !important;
      }
      .buffered-bar {
        background: color-mix(in srgb, var(--primary) 34%, var(--surface-container-highest)) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: 1 !important;
        pointer-events: none !important;
      }
      .player-slider .range {
        background: var(--primary) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: 2 !important;
      }
      .chapter-marker:not(.segment-marker) {
        background-color: transparent !important;
        border-left: 3px solid var(--surface-container) !important;
        border-radius: 0 !important;
        box-sizing: border-box !important;
        opacity: 1 !important;
        z-index: 3 !important;
        pointer-events: none !important;
      }
      .chapter-marker:not(.segment-marker)[style*="left: 0%"],
      .chapter-marker:not(.segment-marker)[style*="left:0%"] {
        border-left: none !important;
      }
      .chapter-marker.segment-marker {
        z-index: 4 !important;
        height: 5px !important;
        top: auto !important;
        bottom: 0 !important;
        transform: none !important;
        border-left: none !important;
        opacity: 1 !important;
      }
      .player-slider [data-melt-slider-thumb] {
        z-index: 5 !important;
        width: 6px !important;
        height: 28px !important;
        border-radius: 9999px !important;
        background: var(--primary) !important;
        border: 2px solid var(--surface-container) !important;
        box-sizing: content-box !important;
        transition: transform 140ms var(--yt-md3-ease) !important;
      }
      .player-slider [data-melt-slider-thumb]:hover {
        transform: translate(-50%, -50%) scale(1.15) !important;
      }
      .timeline.tooltip, .tooltip.thumb {
        z-index: 10 !important;
      }
      .volume-control {
        border-radius: 9999px !important;
        background: var(--surface-container-high) !important;
        border: none !important;
      }
      .volume-control > i {
        color: var(--on-surface) !important;
      }
      .seek-double-click {
        opacity: 1 !important;
        background-color: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
      }
      .player-error {
        background-color: var(--surface-container-high) !important;
        opacity: 1 !important;
      }
      [part="captions"] [part="cue"] {
        --cue-bg-color: #141316 !important;
      }

      /* Dialogs, Menus, Bulk Actions Bar */
      dialog, menu, [data-melt-combobox-content] {
        background-color: var(--surface-container-high) !important;
        border: none !important;
        border-radius: 20px !important;
        box-shadow: none !important;
      }
      .bulk-actions:not([role="toolbar"]) {
        background-color: transparent !important;
        padding: 0 !important;
        margin: 0 0 8px 0 !important;
        border: none !important;
        box-shadow: none !important;
      }
      .bulk-actions[role="toolbar"] {
        background-color: var(--surface-container) !important;
        border-radius: 20px !important;
        border: none !important;
        box-shadow: none !important;
      }
      .bulk-actions button, button.yt-bulk-btn,
      .video-actions button {
        border-radius: 10px !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      .bulk-actions button, button.yt-bulk-btn {
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        padding: 0 18px !important;
        height: 40px !important;
      }
      .bulk-actions button:hover, button.yt-bulk-btn:hover,
      .video-actions button:hover {
        background-color: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      .bulk-actions button:active, button.yt-bulk-btn:active,
      .video-actions button:active {
        transform: scale(0.95) !important;
        border-radius: 10px !important;
      }
      .yt-reco-chips {
        scrollbar-width: none !important;
        -ms-overflow-style: none !important;
      }
      .yt-reco-chips::-webkit-scrollbar {
        display: none !important;
      }

      /* Disable BeerCSS radial ripple / state overlays on custom MD3 controls */
      .yt-reco-bar button::before, .yt-reco-bar button::after,
      .yt-reco-bar a::before, .yt-reco-bar a::after,
      .yt-reco-modal button::before, .yt-reco-modal button::after,
      .yt-reco-modal a::before, .yt-reco-modal a::after,
      .yt-reco-menu button::before, .yt-reco-menu button::after,
      .yt-reco-more-btn::before, .yt-reco-more-btn::after,
      .yt-reco-snack button::before, .yt-reco-snack button::after {
        display: none !important;
        content: none !important;
      }

      /* Keyframe Animations */
      @keyframes ytMd3Spin {
        from { transform: rotate(0deg); }
        to { transform: rotate(360deg); }
      }
      @keyframes ytMd3DialogIn {
        from { opacity: 0; transform: scale(0.94) translateY(8px); }
        to { opacity: 1; transform: scale(1) translateY(0); }
      }
      @keyframes ytMd3PopIn {
        from { opacity: 0; transform: scale(0.94) translateY(-4px); }
        to { opacity: 1; transform: scale(1) translateY(0); }
      }
      @keyframes ytMd3SnackIn {
        from { opacity: 0; transform: translate(-50%, 14px) scale(0.96); }
        to { opacity: 1; transform: translate(-50%, 0) scale(1); }
      }

      /* Homepage Recommendation Toolbar (Borderless Multi-Block Kazumi Header) */
      .yt-reco-bar {
        display: flex !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 10px !important;
        flex-wrap: wrap !important;
        margin: 6px 0 18px 0 !important;
        padding: 8px 10px !important;
        border-radius: 16px !important;
        background: var(--surface-container) !important;
        border: none !important;
        box-shadow: none !important;
      }
      .yt-reco-group {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }

      /* Segmented Track & Sliding Concentric Pill Indicator */
      .yt-reco-seg {
        position: relative !important;
        display: inline-flex !important;
        align-items: stretch !important;
        gap: 0 !important;
        padding: 4px !important;
        height: 42px !important;
        box-sizing: border-box !important;
        border-radius: 12px !important;
        background: var(--surface-container-highest) !important;
        border: none !important;
        box-shadow: none !important;
        overflow: hidden !important;
      }
      .yt-reco-seg-thumb {
        position: absolute !important;
        top: 4px !important;
        bottom: 4px !important;
        left: 0 !important;
        z-index: 0 !important;
        pointer-events: none !important;
        border-radius: 8px !important;
        background: var(--primary-container) !important;
        opacity: 0;
        transition: transform 280ms var(--yt-md3-ease), width 280ms var(--yt-md3-ease), opacity 180ms ease !important;
        will-change: transform, width;
      }
      .yt-reco-seg.has-thumb .yt-reco-seg-thumb {
        opacity: 1;
      }
      body .yt-reco-seg button.yt-reco-seg-btn {
        position: relative !important;
        z-index: 1 !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 5px !important;
        height: 100% !important;
        min-height: 0 !important;
        min-inline-size: 0 !important;
        padding: 0 16px !important;
        margin: 0 !important;
        border: none !important;
        border-radius: 8px !important;
        background: transparent !important;
        box-shadow: none !important;
        font-size: 13.5px !important;
        font-weight: 500 !important;
        line-height: 1 !important;
        letter-spacing: 0.01em !important;
        color: var(--on-surface-variant) !important;
        cursor: pointer !important;
        white-space: nowrap !important;
        transition: color 200ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active {
        background: var(--primary-container) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn.is-active,
      body .yt-reco-seg button.yt-reco-seg-btn.is-active:hover,
      body .yt-reco-seg button.yt-reco-seg-btn.is-active:active {
        color: var(--on-primary-container) !important;
        font-weight: 600 !important;
        border-radius: 8px !important;
        background: transparent !important;
      }
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active:hover,
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active:active {
        background: var(--primary-container) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn:hover:not(.is-active) {
        color: var(--on-surface) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn:active {
        transform: scale(0.94) !important;
        border-radius: 8px !important;
      }

      /* Rounded-Rectangle MD3 Action Buttons */
      .yt-reco-actions {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }
      body button.yt-reco-pill,
      body a.yt-reco-pill {
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 6px !important;
        height: 40px !important;
        min-height: 40px !important;
        min-inline-size: 0 !important;
        padding: 0 16px !important;
        margin: 0 !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: none !important;
        text-decoration: none !important;
        font-size: 13.5px !important;
        font-weight: 500 !important;
        line-height: 1 !important;
        white-space: nowrap !important;
        cursor: pointer !important;
        background: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease), border-radius 200ms var(--yt-md3-ease) !important;
      }
      body button.yt-reco-pill:hover,
      body a.yt-reco-pill:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill:active,
      body a.yt-reco-pill:active {
        transform: scale(0.95) !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-pill.yt-pill-accent,
      body a.yt-reco-pill.yt-pill-accent {
        background: var(--tertiary-container) !important;
        color: var(--on-tertiary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-accent:hover,
      body a.yt-reco-pill.yt-pill-accent:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-filled,
      body a.yt-reco-pill.yt-pill-filled {
        background: var(--primary) !important;
        color: var(--on-primary) !important;
        font-weight: 600 !important;
      }
      body button.yt-reco-pill.yt-pill-filled:hover,
      body a.yt-reco-pill.yt-pill-filled:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-icon {
        width: 40px !important;
        height: 40px !important;
        min-height: 40px !important;
        min-inline-size: 40px !important;
        padding: 0 !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-pill i,
      body a.yt-reco-pill i {
        font-size: 18px !important;
        line-height: 1 !important;
      }
      body button.yt-reco-pill.is-spinning i {
        animation: ytMd3Spin 650ms var(--yt-md3-ease) infinite !important;
      }

      /* Mobile Phone Toolbar Merge: hide standalone Bulk actions row & host it in .yt-reco-actions */
      body button.yt-reco-mobile-bulk-btn {
        display: none !important;
      }
      html.yt-mobile-phone main#main-content:has(#yt-reco-home-bar) .bulk-actions:not([role="toolbar"]) {
        display: none !important;
      }
      html.yt-mobile-phone body button.yt-reco-mobile-bulk-btn:not(.yt-bulk-proxy-unavailable) {
        display: inline-flex !important;
      }
      html.yt-mobile-phone .yt-reco-bar {
        padding: 6px 8px !important;
        gap: 6px !important;
        margin: 4px 0 12px 0 !important;
        border-radius: 20px !important;
      }
      html.yt-mobile-phone .yt-reco-group {
        width: 100% !important;
        gap: 6px !important;
      }
      html.yt-mobile-phone .yt-reco-seg {
        height: 36px !important;
        padding: 3px !important;
      }
      html.yt-mobile-phone .yt-reco-seg-thumb {
        top: 3px !important;
        bottom: 3px !important;
      }
      html.yt-mobile-phone body .yt-reco-seg button.yt-reco-seg-btn {
        padding: 0 11px !important;
        font-size: 12.5px !important;
      }
      html.yt-mobile-phone .yt-reco-actions {
        width: 100% !important;
        display: flex !important;
        flex-wrap: wrap !important;
        overflow-x: visible !important;
        gap: 6px !important;
      }
      html.yt-mobile-phone .yt-reco-actions::-webkit-scrollbar {
        display: none !important;
      }
      html.yt-mobile-phone body button.yt-reco-pill,
      html.yt-mobile-phone body a.yt-reco-pill {
        height: 34px !important;
        min-height: 34px !important;
        padding: 0 8px !important;
        gap: 3px !important;
        font-size: 11.5px !important;
        flex-shrink: 0 !important;
      }
      html.yt-mobile-phone body button.yt-reco-pill i,
      html.yt-mobile-phone body a.yt-reco-pill i {
        font-size: 15px !important;
      }
      @media (max-width: 768px) {
        main#main-content:has(#yt-reco-home-bar) .bulk-actions:not([role="toolbar"]) {
          display: none !important;
        }
        body button.yt-reco-mobile-bulk-btn:not(.yt-bulk-proxy-unavailable) {
          display: inline-flex !important;
        }
        body .yt-reco-bar {
          padding: 6px 8px !important;
          gap: 6px !important;
          margin: 4px 0 12px 0 !important;
          border-radius: 20px !important;
        }
        body .yt-reco-group {
          width: 100% !important;
          gap: 6px !important;
        }
        body .yt-reco-seg {
          height: 36px !important;
          padding: 3px !important;
        }
        body .yt-reco-seg-thumb {
          top: 3px !important;
          bottom: 3px !important;
        }
        body .yt-reco-seg button.yt-reco-seg-btn {
          padding: 0 11px !important;
          font-size: 12.5px !important;
        }
        body .yt-reco-actions {
          width: 100% !important;
          display: flex !important;
          flex-wrap: nowrap !important;
          overflow-x: auto !important;
          gap: 5px !important;
          scrollbar-width: none !important;
          -ms-overflow-style: none !important;
        }
        body .yt-reco-actions::-webkit-scrollbar {
          display: none !important;
        }
        body button.yt-reco-pill,
        body a.yt-reco-pill {
          height: 34px !important;
          min-height: 34px !important;
          padding: 0 8px !important;
          gap: 3px !important;
          font-size: 11.5px !important;
          flex-shrink: 0 !important;
        }
        body button.yt-reco-pill i,
        body a.yt-reco-pill i {
          font-size: 15px !important;
        }
      }

      /* Card Top-Right Action Button (Clean Circular M3 Icon Button) */
      .yt-reco-card-host { position: relative !important; }
      body button.yt-reco-more-btn {
        display: none !important;
      }
      body button.yt-reco-more-btn:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
        transform: scale(1.06);
      }
      body button.yt-reco-more-btn:active {
        transform: scale(0.92) !important;
        border-radius: 9999px !important;
      }
      body button.yt-reco-more-btn i {
        font-size: 18px !important;
        line-height: 1 !important;
      }

      /* Context Menu (anchored to card so it scrolls naturally with the card) */
      .yt-reco-menu {
        position: absolute;
        z-index: 9999;
        min-width: 148px;
        max-width: 184px;
        padding: 4px;
        border-radius: 14px !important;
        background: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        box-shadow: 0 6px 20px rgb(0 0 0 / 32%) !important;
        transform-origin: top right;
        animation: ytMd3PopIn 180ms var(--yt-md3-ease) both;
      }
      body button.yt-reco-menu-item {
        width: 100% !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-start !important;
        gap: 8px !important;
        padding: 7px 10px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 34px !important;
        border: none !important;
        border-radius: 10px !important;
        background: transparent !important;
        color: var(--on-surface) !important;
        font-size: 13px !important;
        text-align: left !important;
        cursor: pointer !important;
        transition: background-color 160ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      body button.yt-reco-menu-item:hover {
        background: var(--surface-container-highest) !important;
      }
      body button.yt-reco-menu-item:active {
        transform: scale(0.97) !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-menu-item i { font-size: 16px !important; }

      /* Compact fallback for native card menu if ever opened */
      article .thumbnail-details menu {
        min-width: 148px !important;
        max-width: 184px !important;
        padding: 4px !important;
        border-radius: 14px !important;
      }
      article .thumbnail-details menu > li > a,
      article .thumbnail-details menu > li > button {
        padding: 6px 10px !important;
        min-height: 32px !important;
        font-size: 12.5px !important;
      }

      /* Snackbar */
      .yt-reco-snack {
        position: fixed;
        left: 50%;
        bottom: 24px;
        transform: translateX(-50%);
        z-index: 10002;
        display: inline-flex;
        align-items: center;
        gap: 14px;
        padding: 11px 18px;
        border-radius: 16px !important;
        background: var(--inverse-surface) !important;
        color: var(--inverse-on-surface) !important;
        border: none !important;
        box-shadow: none !important;
        font-size: 13.5px;
        font-weight: 500;
        animation: ytMd3SnackIn 220ms var(--yt-md3-ease) both;
      }
      body .yt-reco-snack button {
        border: none !important;
        border-radius: 8px !important;
        background: transparent !important;
        color: var(--inverse-primary) !important;
        font-weight: 700 !important;
        cursor: pointer !important;
        padding: 5px 10px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 0 !important;
      }

      /* Filter & Recommendation Modal (Solid Opaque MD3 Surface) */
      .yt-reco-modal-bg {
        position: fixed;
        inset: 0;
        z-index: 10000;
        background: transparent;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 16px;
      }
      .yt-reco-modal {
        width: min(680px, 100%);
        max-height: 86vh;
        display: flex;
        flex-direction: column;
        gap: 14px;
        padding: 24px;
        border-radius: 28px !important;
        background: var(--surface-container) !important;
        color: var(--on-surface) !important;
        border: 2px solid var(--primary-container) !important;
        box-shadow: none !important;
        overflow: hidden;
        animation: ytMd3DialogIn 220ms var(--yt-md3-ease) both;
      }
      .yt-reco-modal-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
      }
      .yt-reco-modal-head h3 { margin: 0; font-size: 18px; font-weight: 600; }
      .yt-reco-status-tag {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 12px;
        border-radius: 10px !important;
        font-size: 12px;
        font-weight: 500;
        background: var(--tertiary-container) !important;
        color: var(--on-tertiary-container) !important;
      }
      .yt-reco-dot { width: 8px; height: 8px; border-radius: 9999px; }
      .yt-reco-input-row {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        align-items: center;
      }
      .yt-reco-input {
        flex: 1;
        min-width: 180px;
        border-radius: 10px !important;
        padding: 10px 18px !important;
        margin: 0 !important;
        height: 42px !important;
        font-size: 13.5px !important;
        background: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
        border: none !important;
        outline: none !important;
        transition: background-color 180ms var(--yt-md3-ease) !important;
      }
      .yt-reco-input:focus {
        background: var(--surface-container-high) !important;
        box-shadow: inset 0 0 0 2px var(--primary) !important;
      }
      .yt-reco-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        overflow-y: auto;
        max-height: 240px;
        padding: 10px;
        border-radius: 18px !important;
        background: var(--surface-container-low) !important;
      }
      .yt-reco-chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 12px;
        border-radius: 9999px !important;
        font-size: 12.5px;
        background: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
      }
      body .yt-reco-chip button {
        border: none !important;
        border-radius: 9999px !important;
        background: transparent !important;
        color: inherit !important;
        cursor: pointer !important;
        padding: 0 3px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 0 !important;
        min-inline-size: 0 !important;
        font-size: 15px !important;
        line-height: 1 !important;
      }
      body .yt-reco-chip button:hover { color: var(--error) !important; }
      .yt-reco-modal-foot {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        padding-top: 10px;
      }
      .yt-touch-hud {
        position: fixed;
        left: 50%;
        top: 50%;
        transform: translate(-50%, -50%);
        z-index: 10001;
        padding: 10px 18px;
        border-radius: 9999px !important;
        background: var(--inverse-surface) !important;
        color: var(--inverse-on-surface) !important;
        border: none !important;
        font-size: 14px;
        font-weight: 600;
        pointer-events: none;
      }
    `;
    document.head.appendChild(style);
  }

