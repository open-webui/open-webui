<script lang="ts">
	import { applyTetherToken } from '$lib/utils/tether';

	import DOMPurify from 'dompurify';
	import MfaChallengeForm from '$lib/components/auth/MfaChallenge.svelte';
	import { mfaRequest, type MfaChallenge } from '$lib/apis/auths/mfa';
	let mfaChallenge: MfaChallenge | null = null;
	let pendingApproval = false;
	import { marked } from 'marked';

	import { toast } from 'svelte-sonner';

	import { onMount, getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';

	import { getBackendConfig } from '$lib/apis';
	import { getUserSettings } from '$lib/apis/users';
	import { setAppFontFamily, setTextScale } from '$lib/utils/text-scale';
	import {
		ldapUserSignIn,
		getSessionUser,
		userSignIn,
		userSignUp,
		updateUserTimezone
	} from '$lib/apis/auths';

	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { WEBUI_NAME, config, user, socket } from '$lib/stores';

	import { generateInitialsImage, canvasPixelTest, getUserTimezone } from '$lib/utils';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import OnBoarding from '$lib/components/OnBoarding.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import { redirect } from '@sveltejs/kit';

	const i18n = getContext('i18n');

	let loaded = false;

	let mode = $config?.features.enable_ldap ? 'ldap' : 'signin';

	let form = null;

	let name = '';
	let email = '';
	let password = '';
	let confirmPassword = '';

	let ldapUsername = '';

	let submitting = false;
	let signInError = '';

	const labelClass = 'mb-1 block text-xs text-base-800 dark:text-base-200';
	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const primaryButtonClass =
		'flex h-7 w-full items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 aria-disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0';
	const secondaryButtonClass =
		'flex h-7 w-full items-center justify-center gap-2 rounded-lg bg-base-100 px-2.5 text-xs font-normal text-base-800 transition hover:bg-base-100/70 dark:bg-base-850 dark:text-base-0 dark:hover:bg-base-850/60';
	const linkClass =
		'text-base-800 transition-colors hover:text-base-900 dark:text-base-200 dark:hover:text-base-0';

	const setSessionUser = async (sessionUser, redirectPath: string | null = null) => {
		if (sessionUser) {
			if (sessionUser.next_step === 'pending') {
				pendingApproval = true;
				return;
			}
			if (sessionUser.challenge_token) {
				mfaChallenge = sessionUser;
				password = '';
				confirmPassword = '';
				return;
			}
			if (window.tether && sessionUser.token) {
				try {
					const access = await window.tether.signedIn(sessionUser.token);
					sessionUser = { ...sessionUser, token: access.token, expires_at: access.expiresAt };
					await applyTetherToken(access);
				} catch (error) {
					toast.error(String(error));
					signInError = String(error);
					return;
				}
			}
			if (sessionUser.token) {
				try {
					const userSettings = await getUserSettings(sessionUser.token);
					setTextScale(userSettings?.ui?.textScale ?? 1);
					setAppFontFamily(userSettings?.ui?.fontFamily ?? null);
				} catch (error) {
					console.error('Failed to load Interface settings:', error);
				}
			}
			toast.success($i18n.t(`You're now logged in.`));
			if (sessionUser.token) {
				localStorage.token = sessionUser.token;
			}
			$socket.emit('user-join', { auth: { token: sessionUser.token } });
			await user.set(sessionUser);
			await config.set(await getBackendConfig());

			// Update user timezone
			const timezone = getUserTimezone();
			if (sessionUser.token && timezone) {
				updateUserTimezone(sessionUser.token, timezone);
			}

			if (!redirectPath) {
				redirectPath =
					sessionStorage.getItem('auth:continue') || $page.url.searchParams.get('redirect') || '/';
			}

			await goto(redirectPath);
			localStorage.removeItem('redirectPath');
		}
	};

	const signInHandler = async () => {
		const sessionUser = await userSignIn(email, password).catch((error) => {
			toast.error(`${error}`);
			signInError = `${error}`;
			return null;
		});

		await setSessionUser(sessionUser);
	};

	const signUpHandler = async () => {
		if ($config?.features?.enable_signup_password_confirmation) {
			if (password !== confirmPassword) {
				toast.error($i18n.t('Passwords do not match.'));
				return;
			}
		}

		const sessionUser = await userSignUp(name, email, password, generateInitialsImage(name)).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);

		await setSessionUser(sessionUser);
	};

	const ldapSignInHandler = async () => {
		const sessionUser = await ldapUserSignIn(ldapUsername, password).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		await setSessionUser(sessionUser);
	};

	const submitHandler = async () => {
		if (submitting) {
			return;
		}

		submitting = true;
		try {
			if (mode === 'ldap') {
				await ldapSignInHandler();
			} else if (mode === 'signin') {
				await signInHandler();
			} else {
				await signUpHandler();
			}
		} finally {
			submitting = false;
		}
	};

	const oauthCallbackHandler = async () => {
		// Get the value of the 'token' cookie
		function getCookie(name) {
			const match = document.cookie.match(
				new RegExp('(?:^|; )' + name.replace(/([.$?*|{}()[\]\\/+^])/g, '\\$1') + '=([^;]*)')
			);
			return match ? decodeURIComponent(match[1]) : null;
		}

		const token = getCookie('token');
		if (!token) {
			return;
		}

		const sessionUser = await getSessionUser(token).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (!sessionUser) {
			return;
		}

		localStorage.token = token;
		await setSessionUser(
			sessionUser,
			sessionStorage.getItem('auth:continue') || localStorage.getItem('redirectPath') || null
		);
	};

	let onboarding = false;

	onMount(async () => {
		const redirectPath = $page.url.searchParams.get('redirect');
		const logout = $page.url.searchParams.get('state') === 'logout';

		if ($user && !logout) {
			goto(redirectPath || '/');
		} else {
			if (redirectPath) {
				localStorage.setItem('redirectPath', redirectPath);
			}
		}

		const error = $page.url.searchParams.get('error');
		if (error) {
			toast.error(error);
		}

		if ($page.url.searchParams.has('mfa')) {
			localStorage.removeItem('token');
			try {
				mfaChallenge = await mfaRequest('challenge');
			} catch (error) {
				toast.error(error instanceof Error ? error.message : String(error));
			}
			loaded = true;
			return;
		}
		if ($page.url.searchParams.has('pending')) {
			pendingApproval = true;
			loaded = true;
			return;
		}
		if (!logout) await oauthCallbackHandler();
		form = $page.url.searchParams.get('form');

		// Auto-redirect to SSO when OAUTH_AUTO_REDIRECT is enabled and the
		// deployment is unambiguously SSO-only (single provider, no login form,
		// no LDAP). Suppressed after logout, by ?form=, ?error=, onboarding,
		// trusted-header auth, or an existing session/token.
		if ($config?.oauth?.auto_redirect && !logout && !form && !error) {
			const providers = Object.keys($config?.oauth?.providers ?? {});
			if (
				providers.length === 1 &&
				$config?.features?.auth !== false &&
				$config?.features?.enable_login_form === false &&
				!$config?.features?.enable_ldap &&
				!$config?.features?.auth_trusted_header &&
				!$config?.onboarding &&
				!localStorage.token &&
				!document.cookie.split('; ').some((c) => c.startsWith('token='))
			) {
				window.location.href = `${WEBUI_BASE_URL}/oauth/${providers[0]}/login`;
				return;
			}
		}

		loaded = true;

		if (($config?.features?.auth_trusted_header ?? false) || $config?.features?.auth === false) {
			await signInHandler();
		} else {
			onboarding = $config?.onboarding ?? false;
		}
	});
</script>

<svelte:head>
	<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<title>
		{`${$WEBUI_NAME}`}
	</title>
</svelte:head>

<OnBoarding
	bind:show={onboarding}
	getStartedHandler={() => {
		onboarding = false;
		mode = $config?.features.enable_ldap ? 'ldap' : 'signup';
	}}
/>

<div class="w-full h-dvh text-white relative" id="auth-page">
	<div id="main-content" tabindex="-1" class="sr-only start-0 top-0"></div>
	<div class="w-full h-full absolute top-0 start-0 bg-base-0 dark:bg-base-1000"></div>

	<div class="w-full absolute top-0 start-0 end-0 h-8 drag-region" />

	{#if loaded && !onboarding}
		<div
			class="fixed inset-0 h-dvh overflow-y-auto bg-transparent w-full z-50 text-base-900 dark:text-base-100"
			id="auth-container"
		>
			<div class="w-full p-6 min-h-full flex flex-col">
				{#if mfaChallenge}
					<div class="my-auto mx-auto w-full sm:max-w-xs shrink-0">
						<MfaChallengeForm
							challenge={mfaChallenge}
							onComplete={setSessionUser}
							onCancel={() => {
								mfaChallenge = null;
								window.location.href = '/auth?state=logout&form=signin';
							}}
						/>
					</div>
				{:else if pendingApproval}
					<p class="my-auto text-center text-xs text-base-600 dark:text-base-400">
						{$i18n.t('Your account is awaiting administrator approval.')}
					</p>
				{:else if ($config?.features.auth_trusted_header ?? false) || $config?.features.auth === false}
					{#if signInError}
						<p
							role="alert"
							class="my-auto mx-auto max-w-md text-center text-xs text-red-600 dark:text-red-400"
						>
							{signInError}
						</p>
					{:else}
						<div
							class="my-auto flex items-center justify-center gap-2 text-xs text-base-600 dark:text-base-400"
						>
							{$i18n.t('Signing in to {{WEBUI_NAME}}', { WEBUI_NAME: $WEBUI_NAME })}
							<Spinner className="size-3" />
						</div>
					{/if}
				{:else}
					<div class="my-auto flex flex-col justify-center items-center">
						<div id="auth-login-card" class="my-auto w-full sm:max-w-xs">
							{#if $config?.metadata?.auth_logo_position === 'center'}
								<div class="flex justify-center mb-6">
									<!-- LICENSE covers this Open WebUI sign-in logo.
									Do not alter, remove, obscure, or replace it except as LICENSE permits:
									https://docs.openwebui.com/license. -->
									<img
										id="logo"
										crossorigin="anonymous"
										src="{WEBUI_BASE_URL}/static/favicon.png"
										class="size-24 rounded-full"
										alt="{$WEBUI_NAME} logo"
									/>
								</div>
							{/if}
							<form
								class="flex flex-col"
								on:submit={(e) => {
									e.preventDefault();
									submitHandler();
								}}
							>
								<div>
									<h1 class="text-base font-medium tracking-tight">
										{#if $config?.onboarding ?? false}
											{$i18n.t(`Get started with {{WEBUI_NAME}}`, { WEBUI_NAME: $WEBUI_NAME })}
										{:else if mode === 'ldap'}
											{$i18n.t(`Sign in to {{WEBUI_NAME}} with LDAP`, { WEBUI_NAME: $WEBUI_NAME })}
										{:else if mode === 'signin'}
											{$i18n.t(`Sign in to {{WEBUI_NAME}}`, { WEBUI_NAME: $WEBUI_NAME })}
										{:else}
											{$i18n.t(`Sign up to {{WEBUI_NAME}}`, { WEBUI_NAME: $WEBUI_NAME })}
										{/if}
									</h1>

									{#if $config?.onboarding ?? false}
										<p class="mt-1 text-[0.6875rem] text-base-600 dark:text-base-400">
											{$WEBUI_NAME}
											{$i18n.t(
												'does not make any external connections, and your data stays securely on your locally hosted server.'
											)}
										</p>
									{/if}
								</div>

								{#if $config?.features.enable_login_form || $config?.features.enable_ldap || form}
									<div class="mt-5 flex flex-col gap-2.5">
										{#if mode === 'signup'}
											<div>
												<label for="name" class={labelClass}>{$i18n.t('Name')}</label>
												<input
													bind:value={name}
													type="text"
													id="name"
													class={inputClass}
													autocomplete="name"
													placeholder={$i18n.t('Enter Your Full Name')}
													required
												/>
											</div>
										{/if}

										{#if mode === 'ldap'}
											<div>
												<label for="username" class={labelClass}>{$i18n.t('Username')}</label>
												<input
													bind:value={ldapUsername}
													type="text"
													class={inputClass}
													autocomplete="username"
													name="username"
													id="username"
													placeholder={$i18n.t('Enter Your Username')}
													required
												/>
											</div>
										{:else}
											<div>
												<label for="email" class={labelClass}>{$i18n.t('Email')}</label>
												<input
													bind:value={email}
													type="text"
													inputmode="email"
													autocapitalize="off"
													autocorrect="off"
													spellcheck="false"
													id="email"
													class={inputClass}
													autocomplete="email"
													name="email"
													placeholder={$i18n.t('Enter Your Email')}
													required
												/>
											</div>
										{/if}

										<div>
											<label for="password" class={labelClass}>{$i18n.t('Password')}</label>
											<SensitiveInput
												variant="settings"
												bind:value={password}
												type="password"
												id="password"
												placeholder={$i18n.t('Enter Your Password')}
												autocomplete={mode === 'signup' ? 'new-password' : 'current-password'}
												name="password"
												screenReader={false}
												required
											/>
										</div>

										{#if mode === 'signup' && $config?.features?.enable_signup_password_confirmation}
											<div>
												<label for="confirm-password" class={labelClass}
													>{$i18n.t('Confirm Password')}</label
												>
												<SensitiveInput
													variant="settings"
													bind:value={confirmPassword}
													type="password"
													id="confirm-password"
													placeholder={$i18n.t('Confirm Your Password')}
													autocomplete="new-password"
													name="confirm-password"
													screenReader={false}
													required
												/>
											</div>
										{/if}
									</div>

									<button
										class="mt-5 {primaryButtonClass}"
										type="submit"
										aria-disabled={submitting}
									>
										{#if mode === 'ldap'}
											{$i18n.t('Authenticate')}
										{:else if mode === 'signin'}
											{$i18n.t('Sign in')}
										{:else if $config?.onboarding ?? false}
											{$i18n.t('Create Admin Account')}
										{:else}
											{$i18n.t('Create Account')}
										{/if}

										{#if submitting}
											<Spinner className="size-3" />
										{/if}
									</button>
								{/if}
							</form>

							{#if Object.keys($config?.oauth?.providers ?? {}).length > 0}
								{#if $config?.features.enable_login_form || $config?.features.enable_ldap || form}
									<div
										class="my-4 flex items-center gap-3 text-[0.6875rem] text-base-600 dark:text-base-500"
									>
										<hr class="flex-1 h-px border-0 bg-base-100/50 dark:bg-base-0/[0.04]" />
										{$i18n.t('or')}
										<hr class="flex-1 h-px border-0 bg-base-100/50 dark:bg-base-0/[0.04]" />
									</div>
								{:else}
									<div class="mt-5" />
								{/if}
								<div class="flex flex-col gap-1.5">
									{#if $config?.oauth?.providers?.google}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/google/login`;
											}}
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												viewBox="0 0 48 48"
												class="size-3.5 shrink-0"
												aria-hidden="true"
											>
												<path
													fill="#EA4335"
													d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
												/><path
													fill="#4285F4"
													d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
												/><path
													fill="#FBBC05"
													d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
												/><path
													fill="#34A853"
													d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
												/><path fill="none" d="M0 0h48v48H0z" />
											</svg>
											<span>{$i18n.t('Continue with {{provider}}', { provider: 'Google' })}</span>
										</button>
									{/if}
									{#if $config?.oauth?.providers?.microsoft}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/microsoft/login`;
											}}
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												viewBox="0 0 21 21"
												class="size-3.5 shrink-0"
												aria-hidden="true"
											>
												<rect x="1" y="1" width="9" height="9" fill="#f25022" /><rect
													x="1"
													y="11"
													width="9"
													height="9"
													fill="#00a4ef"
												/><rect x="11" y="1" width="9" height="9" fill="#7fba00" /><rect
													x="11"
													y="11"
													width="9"
													height="9"
													fill="#ffb900"
												/>
											</svg>
											<span>{$i18n.t('Continue with {{provider}}', { provider: 'Microsoft' })}</span
											>
										</button>
									{/if}
									{#if $config?.oauth?.providers?.github}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/github/login`;
											}}
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												viewBox="0 0 24 24"
												class="size-3.5 shrink-0"
												aria-hidden="true"
											>
												<path
													fill="currentColor"
													d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.92 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57C20.565 21.795 24 17.31 24 12c0-6.63-5.37-12-12-12z"
												/>
											</svg>
											<span>{$i18n.t('Continue with {{provider}}', { provider: 'GitHub' })}</span>
										</button>
									{/if}
									{#if $config?.oauth?.providers?.oidc}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/oidc/login`;
											}}
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												fill="none"
												viewBox="0 0 24 24"
												stroke-width="1.5"
												stroke="currentColor"
												class="size-3.5 shrink-0"
												aria-hidden="true"
											>
												<path
													stroke-linecap="round"
													stroke-linejoin="round"
													d="M15.75 5.25a3 3 0 0 1 3 3m3 0a6 6 0 0 1-7.029 5.912c-.563-.097-1.159.026-1.563.43L10.5 17.25H8.25v2.25H6v2.25H2.25v-2.818c0-.597.237-1.17.659-1.591l6.499-6.499c.404-.404.527-1 .43-1.563A6 6 0 1 1 21.75 8.25Z"
												/>
											</svg>

											<span
												>{$i18n.t('Continue with {{provider}}', {
													provider: $config?.oauth?.providers?.oidc ?? 'SSO'
												})}</span
											>
										</button>
									{/if}
									{#if $config?.oauth?.providers?.saml}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/saml/login`;
											}}
										>
											<svg
												xmlns="http://www.w3.org/2000/svg"
												fill="none"
												viewBox="0 0 24 24"
												stroke-width="1.5"
												stroke="currentColor"
												class="size-3.5 shrink-0"
												aria-hidden="true"
											>
												<path
													stroke-linecap="round"
													stroke-linejoin="round"
													d="M15.75 5.25a3 3 0 0 1 3 3m3 0a6 6 0 0 1-7.029 5.912c-.563-.097-1.159.026-1.563.43L10.5 17.25H8.25v2.25H6v2.25H2.25v-2.818c0-.597.237-1.17.659-1.591l6.499-6.499c.404-.404.527-1 .43-1.563A6 6 0 1 1 21.75 8.25Z"
												/>
											</svg>

											<span
												>{$i18n.t('Continue with {{provider}}', {
													provider: $config?.oauth?.providers?.saml ?? 'SSO'
												})}</span
											>
										</button>
									{/if}
									{#if $config?.oauth?.providers?.feishu}
										<button
											class={secondaryButtonClass}
											on:click={() => {
												window.location.href = `${WEBUI_BASE_URL}/oauth/feishu/login`;
											}}
										>
											<span>{$i18n.t('Continue with {{provider}}', { provider: 'Feishu' })}</span>
										</button>
									{/if}
								</div>
							{/if}

							<div
								class="mt-4 flex flex-col items-center gap-1.5 text-[0.6875rem] text-base-600 dark:text-base-400"
							>
								{#if ($config?.features.enable_login_form || $config?.features.enable_ldap || form) && mode !== 'ldap' && $config?.features.enable_signup && !($config?.onboarding ?? false)}
									<div>
										{mode === 'signin'
											? $i18n.t("Don't have an account?")
											: $i18n.t('Already have an account?')}
										<button
											class="{linkClass} font-medium"
											type="button"
											on:click={() => {
												mode = mode === 'signin' ? 'signup' : 'signin';
											}}
										>
											{mode === 'signin' ? $i18n.t('Sign up') : $i18n.t('Sign in')}
										</button>
									</div>
								{/if}

								{#if $config?.features.enable_ldap && $config?.features.enable_login_form}
									<button
										class={linkClass}
										type="button"
										on:click={() => {
											if (mode === 'ldap')
												mode = ($config?.onboarding ?? false) ? 'signup' : 'signin';
											else mode = 'ldap';
										}}
									>
										{mode === 'ldap'
											? $i18n.t('Continue with Email')
											: $i18n.t('Continue with LDAP')}
									</button>
								{/if}
							</div>
						</div>
						{#if $config?.metadata?.login_footer}
							<div class="max-w-3xl mx-auto text-center">
								<div class="mt-2 text-[0.6875rem] text-base-600 dark:text-base-400 marked">
									{@html DOMPurify.sanitize(
										marked($config?.metadata?.login_footer, { async: false })
									)}
								</div>
							</div>
						{/if}
					</div>
				{/if}
			</div>
		</div>

		{#if !$config?.metadata?.auth_logo_position || $config?.metadata?.auth_logo_position === 'top-right'}
			<div
				class="fixed top-0 m-10 z-50"
				class:start-0={!$config?.metadata?.auth_logo_position}
				class:end-0={$config?.metadata?.auth_logo_position === 'top-right'}
			>
				<div class="flex space-x-2">
					<div class=" self-center">
						<!-- LICENSE covers this Open WebUI sign-in logo.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						<img
							id="logo"
							crossorigin="anonymous"
							src="{WEBUI_BASE_URL}/static/favicon.png"
							class=" w-6 rounded-full"
							alt=""
						/>
					</div>
				</div>
			</div>
		{/if}
	{/if}
</div>
