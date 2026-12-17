
const { app, BrowserWindow } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');
const crypto = require('crypto');

const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const FRONTEND_DIST = path.join(__dirname, '..', 'dist');

const BACKEND_HOST = '127.0.0.1';
const BACKEND_PORT = 8000;
const FRONTEND_HOST = '127.0.0.1';
const FRONTEND_PORT = 3000;

let mainWindow = null;
let backendProcess = null;
let frontendServer = null;

// ------------------------------------------------------------
// Persistent application configuration
// ------------------------------------------------------------

function prepareApplicationData() {
    // Development mode:
    // Reuse the existing project database.
    //
    // Packaged mode:
    // Use a separate database in the user's AppData directory.

    const dataDirectory = app.isPackaged
        ? app.getPath('userData')
        : path.join(PROJECT_ROOT, 'data');

    // Keep the JWT secret separate from the database directory.
    // It remains persistent across application launches.

    const secretDirectory = app.getPath('userData');

    fs.mkdirSync(dataDirectory, { recursive: true });
    fs.mkdirSync(secretDirectory, { recursive: true });

    const jwtSecretPath = path.join(
        secretDirectory,
        'jwt-secret.key'
    );

    let jwtSecret;

    if (fs.existsSync(jwtSecretPath)) {
        jwtSecret = fs.readFileSync(jwtSecretPath, 'utf8').trim();
    } else {
        jwtSecret = crypto.randomBytes(48).toString('hex');

        fs.writeFileSync(jwtSecretPath, jwtSecret, {
            encoding: 'utf8',
            flag: 'wx'
        });
    }

    if (jwtSecret.length < 32) {
        throw new Error('The stored JWT secret is invalid.');
    }

    console.log(
        '[IndustrialIQ] Database directory:',
        dataDirectory
    );

    return {
        dataDirectory,
        jwtSecret
    };
}

// ------------------------------------------------------------
// Backend startup
// ------------------------------------------------------------

function startBackend(dataDirectory, jwtSecret) {
    const backendExecutable = path.join(
        process.resourcesPath,
        'backend',
        'IndustrialIQBackend.exe'
    );

    const isPackaged = app.isPackaged;

    let executable;
    let args;
    let workingDirectory;

    if (isPackaged) {
        executable = backendExecutable;
        args = [];
        workingDirectory = path.dirname(backendExecutable);

        if (!fs.existsSync(executable)) {
            throw new Error(
                `Backend executable not found: ${executable}`
            );
        }
    } else {
        executable = path.join(
            PROJECT_ROOT,
            '.venv',
            'Scripts',
            'python.exe'
        );

        args = [
            '-m',
            'uvicorn',
            'src.api:app',
            '--host',
            BACKEND_HOST,
            '--port',
            String(BACKEND_PORT)
        ];

        workingDirectory = PROJECT_ROOT;

        if (!fs.existsSync(executable)) {
            throw new Error(
                `Python environment not found: ${executable}`
            );
        }
    }

    backendProcess = spawn(executable, args, {
        cwd: workingDirectory,
        env: {
            ...process.env,
            INDUSTRIALIQ_DATA_DIR: dataDirectory,
            INDUSTRIALIQ_JWT_SECRET: jwtSecret,
            PYTHONUNBUFFERED: '1'
        },
        stdio: 'inherit',
        windowsHide: true
    });

    backendProcess.on('error', (error) => {
        console.error('[IndustrialIQ] Backend startup error:', error);
    });

    backendProcess.on('exit', (code, signal) => {
        console.log(
            '[IndustrialIQ] Backend exited:',
            { code, signal }
        );

        backendProcess = null;

        if (mainWindow && !mainWindow.isDestroyed()) {
            mainWindow.close();
        }
    });
}

// ------------------------------------------------------------
// Backend health check
// ------------------------------------------------------------

function waitForBackend(maxAttempts = 60) {
    return new Promise((resolve, reject) => {
        let attempts = 0;

        const checkHealth = () => {
            if (!backendProcess || backendProcess.exitCode !== null) {
                reject(new Error('Backend process is not running.'));
                return;
            }

            const request = http.get(
                `http://${BACKEND_HOST}:${BACKEND_PORT}/api/health`,
                (response) => {
                    let body = '';

                    response.on('data', chunk => {
                        body += chunk;
                    });

                    response.on('end', () => {
                        try {
                            const result = JSON.parse(body);

                            const modelsLoaded =
                                result.models_loaded &&
                                result.models_loaded.ai4i_failure_model &&
                                result.models_loaded.nasa_rul_model;

                            if (
                                response.statusCode === 200 &&
                                result.status === 'healthy' &&
                                modelsLoaded
                            ) {
                                resolve();
                                return;
                            }
                        } catch (error) {
                            // Continue waiting for a valid response.
                        }

                        retry();
                    });
                }
            );

            request.setTimeout(2000, () => {
                request.destroy();
            });

            request.on('error', retry);
        };

        const retry = () => {
            attempts++;

            if (attempts >= maxAttempts) {
                reject(
                    new Error('Backend health check timed out.')
                );
                return;
            }

            setTimeout(checkHealth, 1000);
        };

        checkHealth();
    });
}

// ------------------------------------------------------------
// Local frontend HTTP server
// ------------------------------------------------------------

const MIME_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
    '.ttf': 'font/ttf',
    '.eot': 'application/vnd.ms-fontobject',
    '.webp': 'image/webp',
    '.gif': 'image/gif',
    '.map': 'application/json'
};

function startFrontendServer() {
    return new Promise((resolve, reject) => {
        frontendServer = http.createServer((request, response) => {
            if (request.method !== 'GET' && request.method !== 'HEAD') {
                response.writeHead(405);
                response.end('Method Not Allowed');
                return;
            }

            let requestedPath;

            try {
                requestedPath = decodeURIComponent(
                    new URL(
                        request.url,
                        `http://${FRONTEND_HOST}:${FRONTEND_PORT}`
                    ).pathname
                );
            } catch (error) {
                response.writeHead(400);
                response.end('Bad Request');
                return;
            }

            if (requestedPath === '/') {
                requestedPath = '/index.html';
            }

            const filePath = path.resolve(
                FRONTEND_DIST,
                `.${requestedPath}`
            );

            const relativePath = path.relative(
                FRONTEND_DIST,
                filePath
            );

            if (
                relativePath.startsWith('..') ||
                path.isAbsolute(relativePath)
            ) {
                response.writeHead(403);
                response.end('Forbidden');
                return;
            }

            fs.stat(filePath, (error, stats) => {
                if (error || !stats.isFile()) {
                    response.writeHead(404);
                    response.end('Not Found');
                    return;
                }

                const contentType =
                    MIME_TYPES[path.extname(filePath).toLowerCase()] ||
                    'application/octet-stream';

                response.writeHead(200, {
                    'Content-Type': contentType,
                    'X-Content-Type-Options': 'nosniff'
                });

                if (request.method === 'HEAD') {
                    response.end();
                    return;
                }

                const stream = fs.createReadStream(filePath);

                stream.on('error', () => {
                    if (!response.headersSent) {
                        response.writeHead(500);
                    }

                    response.end();
                });

                stream.pipe(response);
            });
        });

        frontendServer.once('error', reject);

        frontendServer.listen(
            FRONTEND_PORT,
            FRONTEND_HOST,
            () => {
                console.log(
                    `[IndustrialIQ] Frontend running at http://${FRONTEND_HOST}:${FRONTEND_PORT}`
                );

                resolve();
            }
        );
    });
}

// ------------------------------------------------------------
// Electron window
// ------------------------------------------------------------

function createMainWindow() {
    mainWindow = new BrowserWindow({
        width: 1440,
        height: 900,
        minWidth: 1100,
        minHeight: 700,
        show: false,
        autoHideMenuBar: true,
        backgroundColor: '#ffffff',

        webPreferences: {
            nodeIntegration: false,
            contextIsolation: true,
            sandbox: true
        }
    });

    mainWindow.once('ready-to-show', () => {
        mainWindow.show();
    });

    mainWindow.webContents.setWindowOpenHandler(() => ({
        action: 'deny'
    }));

    mainWindow.loadURL(
        `http://${FRONTEND_HOST}:${FRONTEND_PORT}`
    );

    mainWindow.on('closed', () => {
        mainWindow = null;
    });
}

// ------------------------------------------------------------
// Application startup
// ------------------------------------------------------------

app.whenReady().then(async () => {
    try {
        console.log('[IndustrialIQ] Starting desktop application...');

        if (!fs.existsSync(path.join(FRONTEND_DIST, 'index.html'))) {
            throw new Error(
                'Frontend build not found. Run npm run build first.'
            );
        }

        const { dataDirectory, jwtSecret } =
            prepareApplicationData();

        startBackend(dataDirectory, jwtSecret);

        console.log('[IndustrialIQ] Waiting for backend...');

        await waitForBackend();

        console.log('[IndustrialIQ] Backend is ready.');

        await startFrontendServer();

        createMainWindow();
    } catch (error) {
        console.error('[IndustrialIQ] Startup failed:', error);

        app.quit();
    }
});

// ------------------------------------------------------------
// Application shutdown
// ------------------------------------------------------------

app.on('before-quit', () => {
    if (frontendServer) {
        frontendServer.close();
        frontendServer = null;
    }

    if (backendProcess) {
        const child = backendProcess;
        backendProcess = null;

        child.kill();
    }
});

app.on('window-all-closed', () => {
    app.quit();
});
