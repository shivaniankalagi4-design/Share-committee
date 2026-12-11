/* Local SVG instrument icons.
   No CDN, network request or database change is required. */

(function () {
  'use strict';

  var drawings = {
    multimeter:
      '<rect x="17" y="6" width="30" height="48" rx="5"/>' +
      '<rect x="22" y="12" width="20" height="11" rx="2"/>' +
      '<path d="M26 18h5m5 0h2"/>' +
      '<circle cx="32" cy="35" r="7"/>' +
      '<path d="m32 35 4-4M25 47h2m10 0h2M23 54v5m18-5v5"/>',

    oscilloscope:
      '<rect x="5" y="12" width="54" height="36" rx="5"/>' +
      '<rect x="11" y="18" width="31" height="23" rx="2"/>' +
      '<path d="m13 31 5-1 4-8 7 15 5-9h6M16 49v5m32-5v5M12 54h40"/>' +
      '<circle cx="50" cy="23" r="3"/>' +
      '<circle cx="50" cy="35" r="3"/>',

    arduino:
      '<rect x="11" y="12" width="42" height="40" rx="5"/>' +
      '<rect x="23" y="23" width="18" height="18" rx="2"/>' +
      '<path d="M5 18h6M5 26h6M5 34h6M5 42h6m42-24h6m-6 8h6m-6 8h6m-6 8h6M20 6v6m8-6v6m8-6v6m8-6v6M20 52v6m8-6v6m8-6v6m8-6v6M27 29h10m-10 6h5"/>',

    raspberry:
      '<rect x="12" y="7" width="40" height="50" rx="5"/>' +
      '<rect x="23" y="23" width="17" height="17" rx="2"/>' +
      '<path d="M12 14H7v11h5m40-9h6v12h-6m0 7h6v12h-6M21 7v8m7-8v8m7-8v8m7-8v8M20 49h22"/>' +
      '<circle cx="20" cy="20" r="1"/>' +
      '<circle cx="44" cy="44" r="1"/>',

    soldering:
      '<rect x="5" y="36" width="27" height="18" rx="3"/>' +
      '<circle cx="13" cy="45" r="3"/>' +
      '<path d="M22 43h5m9 10h22M39 53l8-19m-9-8 7 5 10-17-7-4-10 16Zm0 0-9 12m20-30 4-6M32 47c9 0 4-10 11-10"/>',

    power:
      '<rect x="5" y="15" width="54" height="35" rx="5"/>' +
      '<rect x="11" y="21" width="22" height="12" rx="2"/>' +
      '<path d="M15 27h5m5 0h4M12 41h6m-3-3v6m10-3h6M15 50v5m34-5v5"/>' +
      '<circle cx="45" cy="27" r="5"/>' +
      '<circle cx="42" cy="42" r="2"/>' +
      '<circle cx="52" cy="42" r="2"/>',

    printer:
      '<path d="M12 55V9h40v46M8 55h48M12 18h40M21 45h22l5 6H16l5-6ZM32 18v9m-5 0h10l-3 7h-4l-3-7Zm5 7v6m-5 5v-6h10v6"/>' +
      '<path d="M18 9V5h28v4"/>',

    camera:
      '<path d="m8 19 11 0 5-7h16l5 7h11v32H8V19Z"/>' +
      '<circle cx="32" cy="35" r="12"/>' +
      '<circle cx="32" cy="35" r="6"/>' +
      '<path d="M47 25h3M13 13h6"/>',

    projector:
      '<rect x="5" y="19" width="54" height="29" rx="6"/>' +
      '<circle cx="44" cy="33" r="10"/>' +
      '<circle cx="44" cy="33" r="5"/>' +
      '<path d="M12 27h12m-12 6h12m-12 6h8M16 48v6m32-6v6M13 13h11"/>',

    caliper:
      '<path d="M7 30h50v9H7zM13 13v17m0 9v15m9-41v17m0 9v15M40 21v9m0 9v10m9-28v9m0 9v10M13 54h9m18-5h9M28 30v5m6-5v5m-18-5v5m36-5v5"/>',

    generic:
      '<path d="m32 6 23 13v26L32 58 9 45V19L32 6Zm0 26 23-13M32 32 9 19m23 13v26M20 12l24 14"/>'
  };

  function iconType(name) {
    var text = String(name || '').toLowerCase();

    if (/multimeter|multi meter|voltmeter|ammeter/.test(text)) {
      return 'multimeter';
    }

    if (/oscilloscope|\bdso\b/.test(text)) {
      return 'oscilloscope';
    }

    if (/arduino|microcontroller/.test(text)) {
      return 'arduino';
    }

    if (/raspberry|single.board computer/.test(text)) {
      return 'raspberry';
    }

    if (/solder/.test(text)) {
      return 'soldering';
    }

    if (/power supply|bench supply/.test(text)) {
      return 'power';
    }

    if (/3\s*d\s*print|three.dimensional printer/.test(text)) {
      return 'printer';
    }

    if (/camera|thermal imag/.test(text)) {
      return 'camera';
    }

    if (/projector/.test(text)) {
      return 'projector';
    }

    if (/caliper|calliper|vernier/.test(text)) {
      return 'caliper';
    }

    return 'generic';
  }

  function makeIcon(name, large) {
    var type = iconType(name);
    var element = document.createElement('span');

    element.className =
      (large ? 'equipment-visual' : 'equipment-mini-icon') +
      ' icon-' + type;

    // The instrument name remains visible beside the decorative icon.
    element.setAttribute('aria-hidden', 'true');

    // Only constant SVG markup is inserted.
    // Database values are not inserted into this HTML string.
    element.innerHTML =
      '<svg viewBox="0 0 64 64" ' +
      'xmlns="http://www.w3.org/2000/svg" ' +
      'fill="none" stroke="currentColor" stroke-width="2.3" ' +
      'stroke-linecap="round" stroke-linejoin="round" ' +
      'focusable="false">' +
      drawings[type] +
      '</svg>';

    return element;
  }

  function enhanceIcons() {
    // Large instrument illustrations on catalogue cards.
    document.querySelectorAll('.grid .card').forEach(function (card) {
      var heading = card.querySelector('h3');

      if (!heading || card.querySelector('.equipment-visual')) {
        return;
      }

      heading.parentNode.insertBefore(
        makeIcon(heading.textContent, true),
        heading
      );
    });

    // Small icons in equipment columns of dashboard/report tables.
    document.querySelectorAll('table').forEach(function (table) {
      var headers = table.querySelectorAll(
        'thead tr:first-child th'
      );

      var equipmentColumn = -1;

      headers.forEach(function (header, index) {
        var text = header.textContent.trim().toLowerCase();
        var next = headers[index + 1];

        var nextText = next
          ? next.textContent.trim().toLowerCase()
          : '';

        if (
          text.indexOf('equipment') === 0 ||
          (text === 'name' && nextText === 'category')
        ) {
          equipmentColumn = index;
        }
      });

      if (equipmentColumn < 0) {
        return;
      }

      table.querySelectorAll('tbody tr').forEach(function (row) {
        var cell = row.cells[equipmentColumn];

        if (
          !cell ||
          cell.colSpan > 1 ||
          cell.querySelector('.equipment-mini-icon')
        ) {
          return;
        }

        var strong = cell.querySelector('strong');
        var name = strong
          ? strong.textContent
          : cell.textContent;

        if (!name.trim()) {
          return;
        }

        cell.insertBefore(
          makeIcon(name, false),
          cell.firstChild
        );
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', enhanceIcons);
  } else {
    enhanceIcons();
  }
})();