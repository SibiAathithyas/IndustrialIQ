
/* ============================================================
   IndustrialIQ - Central API Configuration
   File: assets/js/config.js
   ============================================================ */

(function (window) {
    'use strict';

    // Local FastAPI backend.
    // Electron will launch the backend on this address.
    const API_BASE = 'http://127.0.0.1:8000';

    window.INDUSTRIALIQ_API_BASE = API_BASE.replace(/\/$/, '');

    // Helper for constructing API endpoint URLs.
    window.IndustrialIQConfig = Object.freeze({

        apiBase: window.INDUSTRIALIQ_API_BASE,

        apiUrl: function (endpoint) {
            const path = String(endpoint || '');

            return this.apiBase + (
                path.startsWith('/') ? path : '/' + path
            );
        }

    });

    console.log(
        '[IndustrialIQ] API configured:',
        window.INDUSTRIALIQ_API_BASE
    );

})(window);
