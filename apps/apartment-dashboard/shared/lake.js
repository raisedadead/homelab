// The disc keeps its aspect ratio independently of the mountains and their reflection.
export const lake = `
  <div class="dl-landscape" aria-hidden="true">
    <svg class="dl-disc" viewBox="0 0 100 100" fill="var(--dl-light)">
      <circle class="dl-day" cx="50" cy="50" r="50"/>
      <path class="dl-night" d="M79 9A50 50 0 1 0 96 70A38 38 0 1 1 79 9Z"/>
    </svg>
    <svg class="dl-lake" viewBox="0 0 1600 700" preserveAspectRatio="none">
      <defs>
        <linearGradient id="dl-water" x2="0" y2="1">
          <stop stop-color="var(--dl-reflection)"/>
          <stop offset="1" stop-color="var(--dl-deep)"/>
        </linearGradient>
        <radialGradient id="dl-glint" cx="75%" cy="0" r="46%" gradientTransform="translate(.45 0) scale(.4 2.1)">
          <stop stop-color="var(--dl-light)" stop-opacity=".8"/>
          <stop offset="1" stop-color="var(--dl-light)" stop-opacity="0"/>
        </radialGradient>
        <path id="dl-fir" d="M0 0l-3-23-16 2 12-11-11 2 10-11-6 1 9-12-8 3 9-15-5 2 9-39 6 32-3-1 8 14-6-2 9 14-8-3 11 13-10-3 14 14-18-3L2 0Z"/>
        <g id="dl-grove">
          <use href="#dl-fir" transform="translate(-30) scale(.54 .75)"/>
          <use href="#dl-fir" transform="translate(-15) scale(.44 .56)"/>
          <use href="#dl-fir" transform="scale(.8 1)"/>
          <use href="#dl-fir" transform="translate(15) scale(.54 .71)"/>
          <use href="#dl-fir" transform="translate(29) scale(.4 .43)"/>
        </g>
      </defs>
      <g class="dl-night" fill="var(--dl-light)">
        <path d="M970 157l1 6 5 1-5 1-1 6-1-6-5-1 5-1zM1428 275l1 4 4 1-4 1-1 5-1-5-4-1 4-1z"/>
        <g opacity=".64">
          <circle cx="833" cy="227" r="1.3"/><circle cx="1034" cy="112" r="1.8"/>
          <circle cx="1107" cy="205" r="1.1"/><circle cx="1330" cy="143" r="1.4"/>
          <circle cx="1502" cy="193" r="1.3"/><circle cx="895" cy="129" r=".9"/>
          <circle cx="1021" cy="327" r="1.4"/><circle cx="1357" cy="247" r="1.9"/>
          <circle cx="1167" cy="169" r=".8"/><circle cx="939" cy="281" r="1"/>
        </g>
      </g>
      <path fill="var(--dl-light)" opacity=".25" d="M832 397q120-12 159-6l147 6H832Zm229-22q72-7 90-5l124 5Zm213-113q107-8 132-15l115 5Zm41 5 174-7-59 7Z"/>
      <path fill="var(--dl-far)" d="M360 555l173-31 48-14 43 3 37-8 70 7 96-43 62-12 28-17 26-2 31-12 26 12 21 1 53 28 20-3 42 9 35-11 29 6 62-29 25 2 32-15 62-6 95-48 47 4 77-28v215H360Z"/>
      <path fill="var(--dl-haze)" d="M668 539 927 483l56 5 53-11 86 18 35-1 76-16 70 3 117-6v68Z"/>
      <path fill="var(--dl-ridge)" d="M1600 346l-62 30-51 4-48 28-54 11-67 40-33 5-18 13-93 24-26 13-60 10-39 17h551Z"/>
      <path fill="var(--dl-fold)" d="M1180 540l96-27 55-1 62-31 63-18 37-24 54-13 53-33v147Z"/>
      <path fill="var(--dl-fold)" d="M208 542q100-2 207-12l109-12 71-39 41 4 62-20 53 8 71 35 68 7 90 27H208Z"/>
      <path fill="var(--dl-shore)" d="M0 517q67 11 137 11t179 15l125-3 51-13 72-2 73-19 70-2 95 10 52 17 138 11H0Z"/>
      <path fill="url(#dl-water)" d="M0 538h1600v162H0Z"/>
      <path fill="url(#dl-glint)" d="M0 538h1600v162H0Z"/>
      <path fill="var(--dl-light)" opacity=".7" d="M1111 546h153l-98 2Zm64 7h109l-51 2Zm-20 5h75l-17 2Zm-44 10 126-3 57 2Zm58 7 109-1-82 3Zm-47 8h90l-26 2Zm67 7 87-1-44 2Zm-39 9h111l-25 2Zm54 8h105l-67 2Zm-49 10 65-2 49 2Zm63 11 97-2-27 2Z"/>
      <path fill="var(--dl-deep)" opacity=".55" d="M561 551h543l-109 4 36 3-178 7 48 2-280 22Zm692 14h347v65l-163-30 25-5-148-14 51-2-90-7 52-3Z"/>
      <g fill="var(--dl-shore)">
        <path d="M1600 474q-53 4-110 26l-55 12-24 15-79 9-33 18-51 10 352 3Z"/>
        <use href="#dl-grove" transform="translate(1504 514) scale(.56)"/>
        <use href="#dl-grove" transform="translate(1448 527) scale(.8 .48)"/>
        <use href="#dl-grove" transform="translate(1399 540) scale(.46 .37)"/>
        <use href="#dl-fir" transform="translate(1373 539) scale(.25 .3)"/>
        <use href="#dl-grove" transform="translate(1349 549) scale(.38 .23)"/>
      </g>
      <g fill="var(--dl-forest)">
        <path d="M1600 471l-45 15-73 51-83 7-28 13-57 4-39 6 325 2ZM0 492l64 30 96 12 134 19 71-6 67 11 113-13 62 8 44-13 103 19 42 2 27 9 67 11 57 4-156 6-94 16H0Z"/>
        <use href="#dl-grove" transform="translate(1565 501) scale(.9 1.24)"/>
        <use href="#dl-grove" transform="translate(1524 527) scale(-.69 .7)"/>
        <use href="#dl-fir" transform="translate(1473 543) scale(.36 .63)"/>
        <use href="#dl-grove" transform="translate(1451 548) scale(.38 .35)"/>
        <use href="#dl-grove" transform="translate(667 555) scale(.59 .42)"/>
        <use href="#dl-grove" transform="translate(708 564) scale(.61 .27)"/>
        <use href="#dl-grove" transform="translate(753 571) scale(.46 .33)"/>
        <use href="#dl-fir" transform="translate(800 577) scale(.3 .22)"/>
        <path d="M1366 541l16-12h29l13 12h-4v12h-50v-12Z"/>
        <path fill="var(--dl-window)" d="M1378 541h5v7h-5zm19 0h6v6h-6zm10 0h6v6h-6z"/>
      </g>
      <path fill="var(--dl-light)" opacity=".36" d="M607 612h421l-92 2Zm222 26 296-3-35 3Zm147-67h113l-75 2Zm55 32 77-2-32 2Zm275-12h99l-27 2Zm-28 46h175l-108 3Z"/>
      <path fill="var(--bg)" d="M0 520c116 40 235 34 381 67s168 16 299 42 222 6 332 24 179 8 322-2 174-49 266-50v99H0Z"/>
    </svg>
  </div>`;
