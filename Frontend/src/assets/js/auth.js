
(function () {
    'use strict';

    // ==========================================
    // CENTRAL API CONFIGURATION
    // ==========================================

    const API = (
        window.IndustrialIQConfig?.apiBase ||
        window.INDUSTRIALIQ_API_BASE ||
        ''
    ).replace(/\/$/, '');

    if (!API) {
        console.error(
            'IndustrialIQ: API configuration is missing. ' +
            'Ensure config.js loads before auth.js.'
        );
        return;
    }

    const TOKEN_KEY = 'industrialiq_access_token';
    const USER_KEY = 'industrialiq_user';
    const stores = [sessionStorage, localStorage];

    // ==========================================
    // SESSION MANAGEMENT
    // ==========================================

    function getSession() {
        const token =
            sessionStorage.getItem(TOKEN_KEY) ||
            localStorage.getItem(TOKEN_KEY);

        const rawUser =
            sessionStorage.getItem(USER_KEY) ||
            localStorage.getItem(USER_KEY);

        let user = null;

        try {
            user = rawUser ? JSON.parse(rawUser) : null;
        } catch (error) {
            console.error('Unable to read stored user information.', error);
        }

        return { token, user };
    }

    function clearSession() {
        stores.forEach(function (storage) {
            storage.removeItem(TOKEN_KEY);
            storage.removeItem(USER_KEY);
        });
    }

    function saveSession(data, rememberMe) {
        const target = rememberMe ? localStorage : sessionStorage;
        const other = rememberMe ? sessionStorage : localStorage;

        other.removeItem(TOKEN_KEY);
        other.removeItem(USER_KEY);

        target.setItem(TOKEN_KEY, data.access_token);
        target.setItem(USER_KEY, JSON.stringify(data.user));
    }

    // ==========================================
    // MESSAGE HANDLING
    // ==========================================

    function showMessage(element, text, type) {
        if (!element) return;

        element.className = 'alert alert-' + type;
        element.textContent = text;
    }

    // ==========================================
    // API REQUEST HANDLING
    // ==========================================

    async function api(path, options) {
        const response = await fetch(API + path, options || {});

        let data = {};

        try {
            data = await response.json();
        } catch (error) {
            // Response may not contain JSON.
        }

        if (!response.ok) {
            let detail = data.detail || data.message;

            if (Array.isArray(detail)) {
                detail = detail.map(function (item) {
                    return item.msg || 'Invalid input';
                }).join('; ');
            }

            throw new Error(
                typeof detail === 'string'
                    ? detail
                    : 'Request failed (' + response.status + ').'
            );
        }

        return data;
    }

    function bindForm(id, handler) {
        const form = document.getElementById(id);

        if (form) {
            form.addEventListener('submit', handler);
        }
    }

    // ==========================================
    // SIGN IN
    // ==========================================

    async function handleSignIn(event) {
        event.preventDefault();

        const form = event.currentTarget;
        const message = document.getElementById('authMessage');

        if (!form.checkValidity()) {
            form.classList.add('was-validated');
            return;
        }

        const button = form.querySelector('[type="submit"]');

        if (button) {
            button.disabled = true;
            button.textContent = 'Signing in...';
        }

        try {
            const data = await api('/api/auth/login', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    email: document.getElementById('signinEmailInput').value.trim(),
                    password: document.getElementById('signinPasswordInput').value
                })
            });

            const remember =
                document.getElementById('rememberMeCheckbox')?.checked || false;

            saveSession(data, remember);

            window.location.href = '../../index.html';

        } catch (error) {
            showMessage(message, error.message, 'danger');

        } finally {
            if (button) {
                button.disabled = false;
                button.textContent = 'Sign In';
            }
        }
    }

    // ==========================================
    // SIGN UP
    // ==========================================

    async function handleSignUp(event) {
        event.preventDefault();

        const form = event.currentTarget;
        const message = document.getElementById('authMessage');

        if (!form.checkValidity()) {
            form.classList.add('was-validated');
            return;
        }

        const password =
            document.getElementById('signupPasswordInput').value;

        const confirmPassword =
            document.getElementById('signupConfirmPasswordInput').value;

        const role =
            document.getElementById('signupRoleInput')?.value;

        if (password !== confirmPassword) {
            showMessage(message, 'Passwords do not match.', 'warning');
            return;
        }

        if (password.length < 10) {
            showMessage(
                message,
                'Password must contain at least 10 characters.',
                'warning'
            );
            return;
        }

        if (!role) {
            showMessage(
                message,
                'Please select your designation.',
                'warning'
            );
            return;
        }

        const button = form.querySelector('[type="submit"]');

        if (button) {
            button.disabled = true;
            button.textContent = 'Creating account...';
        }

        try {
            await api('/api/auth/register', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    full_name: document.getElementById('signupFullnameInput').value.trim(),
                    email: document.getElementById('signupEmailInput').value.trim(),
                    password: password,
                    role: role
                })
            });

            showMessage(
                message,
                'Account created successfully as ' + role +
                '. You can now sign in.',
                'success'
            );

            form.reset();

            window.setTimeout(function () {
                window.location.href = 'sign-in.html';
            }, 1400);

        } catch (error) {
            showMessage(message, error.message, 'danger');

        } finally {
            if (button) {
                button.disabled = false;
                button.textContent = 'Create Account';
            }
        }
    }

    // ==========================================
    // PASSWORD VISIBILITY TOGGLE
    // ==========================================

    function initializePasswordToggles() {
        const toggles = document.querySelectorAll('.passwordToggler');

        toggles.forEach(function (toggle) {

            // Prevent duplicate event listeners.
            if (toggle.dataset.passwordToggleInitialized === 'true') {
                return;
            }

            toggle.dataset.passwordToggleInitialized = 'true';

            function toggleVisibility(event) {
                event.preventDefault();

                const passwordField = toggle.closest('.password-field');
                const input = passwordField?.querySelector('input');

                if (!input) {
                    console.error('Password input not found for toggle.');
                    return;
                }

                const showPassword = input.type === 'password';

                // Change input visibility.
                input.type = showPassword ? 'text' : 'password';

                // Change eye icon.
                toggle.classList.toggle('ti-eye', showPassword);
                toggle.classList.toggle('ti-eye-off', !showPassword);

                // Update accessibility attributes.
                toggle.setAttribute(
                    'aria-label',
                    showPassword ? 'Hide password' : 'Show password'
                );

                toggle.setAttribute(
                    'aria-pressed',
                    String(showPassword)
                );
            }

            // Mouse interaction.
            toggle.addEventListener('click', toggleVisibility);

            // Keyboard interaction.
            toggle.addEventListener('keydown', function (event) {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    toggle.click();
                }
            });

        });

        console.log(
            'IndustrialIQ: Initialized ' + toggles.length +
            ' password visibility toggles.'
        );
    }

    // ==========================================
    // CURRENT USER
    // ==========================================

    async function getCurrentUser() {
        const session = getSession();

        if (!session.token) return null;

        try {
            const data = await api('/api/auth/me', {
                method: 'GET',
                headers: {
                    Authorization: 'Bearer ' + session.token
                }
            });

            const user = data.user || data;

            // Synchronize profile information with backend.
            const storage = sessionStorage.getItem(TOKEN_KEY)
                ? sessionStorage
                : localStorage;

            storage.setItem(USER_KEY, JSON.stringify(user));

            return user;

        } catch (error) {
            clearSession();
            return null;
        }
    }

    // ==========================================
    // AUTHENTICATION PROTECTION
    // ==========================================

    async function requireAuth() {
        const user = await getCurrentUser();

        if (!user) {
            window.location.replace(
                '/pages/authentication/sign-in.html'
            );

            return null;
        }

        return user;
    }

    // ==========================================
    // LOGOUT
    // ==========================================

    function logout() {
        clearSession();

        window.location.replace(
            '/pages/authentication/sign-in.html'
        );
    }

    // ==========================================
    // PROFILE SYNCHRONIZATION
    // ==========================================

    function updateProfile() {
        const user = getSession().user;

        if (!user) return;

        const values = {
            navUserName: user.full_name || 'Industrial User',
            navUserRole: user.role || 'Operator',
            profileDropdownName: user.full_name || 'Industrial User',
            profileDropdownEmail: user.email || '',
            profileDropdownRole: user.role || 'Operator'
        };

        Object.keys(values).forEach(function (id) {
            const element = document.getElementById(id);

            if (element) {
                element.textContent = values[id];
            }
        });
    }

    // ==========================================
    // PAGE INITIALIZATION
    // ==========================================

    function initializeAuthPage() {

        // Bind authentication forms.
        bindForm('industrialiqSignInForm', handleSignIn);
        bindForm('industrialiqSignUpForm', handleSignUp);

        // Initialize password visibility.
        initializePasswordToggles();

        // Update profile information.
        updateProfile();

        // Bind logout button.
        const logoutButton =
            document.getElementById('industrialIQLogout');

        if (logoutButton) {
            logoutButton.addEventListener('click', logout);
        }
    }

    // Support both normal and late script loading.
    if (document.readyState === 'loading') {
        document.addEventListener(
            'DOMContentLoaded',
            initializeAuthPage,
            { once: true }
        );
    } else {
        initializeAuthPage();
    }

    // ==========================================
    // PUBLIC AUTHENTICATION API
    // ==========================================

    window.IndustrialIQAuth = {
        getSession: getSession,
        clearSession: clearSession,
        saveSession: saveSession,
        getCurrentUser: getCurrentUser,
        requireAuth: requireAuth,
        logout: logout,
        apiBase: API
    };

})();
