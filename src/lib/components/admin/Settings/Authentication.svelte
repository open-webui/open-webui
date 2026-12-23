<script lang="ts">
	import { getAccessToken, clearAccessToken } from '$lib/stores/session';
	import { getBackendConfig } from '$lib/apis';
	import {
		getAdminConfig,
		getLdapConfig,
		getLdapServer,
		getOAuthConfig,
		updateLdapConfig,
		updateLdapServer,
		updateOAuthConfig,
		updateAdminConfig
	} from '$lib/apis/auths';
	import { getGroups } from '$lib/apis/groups';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { config } from '$lib/stores';
	import { getContext, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import { getChangedKeys } from '$lib/utils';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';

	const i18n: any = getContext('i18n');

	let adminConfig: any = null;
	let groups: any[] = [];

	let ENABLE_LDAP = false;
	let LDAP_SERVER = {
		label: '',
		host: '',
		port: null,
		attribute_for_mail: 'mail',
		default_email_domain: '',
		attribute_for_username: 'uid',
		app_dn: '',
		app_dn_password: '',
		search_base: '',
		search_filters: '',
		use_tls: false,
		validate_cert: false,
		certificate_path: '',
		ciphers: '',
		enable_group_management: false,
		enable_group_creation: false,
		attribute_for_groups: 'memberOf'
	};

	let oauthConfig: any = null;
	$: oauthEditable = oauthConfig?.ENABLE_OAUTH_PERSISTENT_CONFIG ?? true;

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: settings = { ...adminConfig, ENABLE_LDAP, ...LDAP_SERVER, ...oauthConfig };
	$: settingLabels = {
		DEFAULT_USER_ROLE: $i18n.t('settings.admin.authentication.defaultUserRole.label'),
		DEFAULT_GROUP_ID: $i18n.t('settings.admin.authentication.defaultGroup.label'),
		ENABLE_LOGIN_FORM: $i18n.t('settings.admin.authentication.loginForm.label'),
		ENABLE_PASSWORD_CHANGE_FORM: $i18n.t('settings.admin.authentication.passwordChangeForm.label'),
		ENABLE_SIGNUP: $i18n.t('settings.admin.authentication.newSignUps.label'),
		ENABLE_API_KEYS: $i18n.t('settings.admin.authentication.apiKeys.label'),
		ENABLE_API_KEYS_ENDPOINT_RESTRICTIONS: $i18n.t(
			'settings.admin.authentication.apiKeyEndpointRestrictions.label'
		),
		API_KEYS_ALLOWED_ENDPOINTS: $i18n.t('settings.admin.authentication.allowedEndpoints.label'),
		ENABLE_REAUTHENTICATION: $i18n.t('Require reauthentication'),
		REAUTHENTICATION_MAX_AGE: $i18n.t('Reauthentication window'),
		BROWSER_SESSION_MAX_AGE: $i18n.t('settings.admin.authentication.browserSessionMaxAge.label'),
		ENABLE_MFA: $i18n.t('Require an authenticator for all users'),
		MFA_ALLOW_OAUTH_BYPASS: $i18n.t('Allow OAuth sign-in without an authenticator'),
		MFA_ALLOW_TRUSTED_HEADER_BYPASS: $i18n.t(
			'Allow trusted-header sign-in without an authenticator'
		),
		SHOW_ADMIN_DETAILS: $i18n.t('settings.admin.authentication.adminDetails.label'),
		ADMIN_EMAIL: $i18n.t('settings.admin.authentication.adminContactEmail.label'),
		PENDING_USER_OVERLAY_TITLE: $i18n.t(
			'settings.admin.authentication.pendingUserOverlayTitle.label'
		),
		PENDING_USER_OVERLAY_CONTENT: $i18n.t(
			'settings.admin.authentication.pendingUserOverlayContent.label'
		),
		ENABLE_LDAP: $i18n.t('settings.admin.authentication.ldap.label'),
		label: $i18n.t('settings.admin.authentication.label.label'),
		host: $i18n.t('settings.admin.authentication.host.label'),
		port: $i18n.t('settings.admin.authentication.port.label'),
		app_dn: $i18n.t('settings.admin.authentication.applicationDn.label'),
		app_dn_password: $i18n.t('settings.admin.authentication.applicationDnPassword.label'),
		attribute_for_mail: $i18n.t('settings.admin.authentication.attributeForMail.label'),
		attribute_for_username: $i18n.t('settings.admin.authentication.attributeForUsername.label'),
		default_email_domain: $i18n.t('settings.admin.authentication.defaultEmailDomain.label'),
		search_base: $i18n.t('settings.admin.authentication.searchBase.label'),
		search_filters: $i18n.t('settings.admin.authentication.searchFilters.label'),
		use_tls: $i18n.t('settings.admin.authentication.tls.label'),
		certificate_path: $i18n.t('settings.admin.authentication.certificatePath.label'),
		validate_cert: $i18n.t('settings.admin.authentication.validateCertificate.label'),
		ciphers: $i18n.t('settings.admin.authentication.ciphers.label'),
		enable_group_management: $i18n.t('settings.admin.authentication.enableGroupManagement.label'),
		enable_group_creation: $i18n.t('settings.admin.authentication.enableGroupCreation.label'),
		attribute_for_groups: $i18n.t('settings.admin.authentication.groupAttribute.label'),
		ENABLE_OAUTH: $i18n.t('settings.admin.authentication.oauthOidc.label'),
		OAUTH_PROVIDER_NAME: $i18n.t('settings.admin.authentication.providerName.label'),
		OPENID_PROVIDER_URL: $i18n.t('settings.admin.authentication.providerUrl.label'),
		OAUTH_CLIENT_ID: $i18n.t('settings.admin.authentication.clientId.label'),
		OAUTH_CLIENT_SECRET: $i18n.t('settings.admin.authentication.clientSecret.label'),
		OPENID_REDIRECT_URI: $i18n.t('settings.admin.authentication.redirectUri.label'),
		OAUTH_SCOPES: $i18n.t('settings.admin.authentication.scopes.label'),
		OAUTH_EMAIL_CLAIM: $i18n.t('settings.admin.authentication.emailClaim.label'),
		OAUTH_USERNAME_CLAIM: $i18n.t('settings.admin.authentication.usernameClaim.label'),
		OAUTH_PICTURE_CLAIM: $i18n.t('settings.admin.authentication.pictureClaim.label'),
		OAUTH_SUB_CLAIM: $i18n.t('settings.admin.authentication.subClaim.label'),
		ENABLE_OAUTH_SIGNUP: $i18n.t('settings.admin.authentication.oauthSignup.label'),
		OAUTH_MERGE_ACCOUNTS_BY_EMAIL: $i18n.t(
			'settings.admin.authentication.mergeAccountsByEmail.label'
		),
		OAUTH_AUTO_REDIRECT: $i18n.t('settings.admin.authentication.autoRedirect.label'),
		OAUTH_ALLOWED_DOMAINS: $i18n.t('settings.admin.authentication.allowedDomains.label'),
		ENABLE_OAUTH_ROLE_MANAGEMENT: $i18n.t('settings.admin.authentication.roleMapping.label'),
		OAUTH_ROLES_CLAIM: $i18n.t('settings.admin.authentication.rolesClaim.label'),
		OAUTH_ADMIN_ROLES: $i18n.t('settings.admin.authentication.adminRoles.label'),
		OAUTH_ALLOWED_ROLES: $i18n.t('settings.admin.authentication.allowedRoles.label'),
		ENABLE_OAUTH_GROUP_MANAGEMENT: $i18n.t(
			'settings.admin.authentication.enableOauthGroupManagement.label'
		),
		ENABLE_OAUTH_GROUP_CREATION: $i18n.t(
			'settings.admin.authentication.enableOauthGroupCreation.label'
		),
		OAUTH_GROUP_CLAIM: $i18n.t('settings.admin.authentication.groupClaim.label'),
		OAUTH_BLOCKED_GROUPS: $i18n.t('settings.admin.authentication.blockedGroups.label'),
		OAUTH_UPDATE_EMAIL_ON_LOGIN: $i18n.t('settings.admin.authentication.updateEmail.label'),
		OAUTH_UPDATE_NAME_ON_LOGIN: $i18n.t('settings.admin.authentication.updateName.label'),
		OAUTH_UPDATE_PICTURE_ON_LOGIN: $i18n.t('settings.admin.authentication.updatePicture.label')
	};
	const sensitiveKeys = ['app_dn_password', 'OAUTH_CLIENT_SECRET'];
	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	const updateLdapServerHandler = async () => {
		await updateLdapConfig(getAccessToken(), ENABLE_LDAP);
		savedConfig = { ...savedConfig, ENABLE_LDAP };
		if (!ENABLE_LDAP) return true;

		// Honor the "Default to memberOf" hint: fall back to the default group
		// attribute when it is left blank while group management is enabled, so
		// the save isn't rejected by the backend's required-field check.
		if (LDAP_SERVER.enable_group_management && !LDAP_SERVER.attribute_for_groups?.trim()) {
			LDAP_SERVER.attribute_for_groups = 'memberOf';
		}

		const res = await updateLdapServer(getAccessToken(), LDAP_SERVER).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) {
			savedConfig = { ...savedConfig, ...structuredClone(LDAP_SERVER) };
		}

		return !!res;
	};

	const updateOAuthHandler = async () => {
		if (!oauthConfig || !oauthEditable) return true;
		const res = await updateOAuthConfig(getAccessToken(), oauthConfig).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) {
			oauthConfig = res;
			savedConfig = { ...savedConfig, ...structuredClone(res) };
		}
		return !!res;
	};

	const updateAdminHandler = async () => {
		if (!adminConfig) return true;
		const res = await updateAdminConfig(getAccessToken(), adminConfig).catch((error) => {
			if (error?.name === 'AbortError') return null;
			toast.error(`${error}`);
			return null;
		});
		if (res?.sessions_revoked) {
			clearAccessToken();
			window.location.href = '/auth?state=logout&form=signin';
			return false;
		}
		if (res) {
			adminConfig = res;
			savedConfig = { ...savedConfig, ...structuredClone(res) };
		}
		return !!res;
	};

	const submitHandler = async () => {
		const ldapSaved = await updateLdapServerHandler();
		const oauthSaved = await updateOAuthHandler();
		if (!ldapSaved || !oauthSaved) return;

		// Save MFA policy last because changing it revokes the current session.
		const adminSaved = await updateAdminHandler();
		if (adminSaved) {
			toast.success($i18n.t('Settings saved successfully!'));
			await config.set(await getBackendConfig());
		}
	};

	onMount(async () => {
		await Promise.all([
			(async () => {
				adminConfig = await getAdminConfig(getAccessToken());
			})(),
			(async () => {
				groups = await getGroups(getAccessToken());
			})(),
			(async () => {
				// Merge into the defaults so any key the backend omits (e.g. an
				// older backend without the group settings) keeps its default.
				LDAP_SERVER = { ...LDAP_SERVER, ...(await getLdapServer(getAccessToken())) };
			})(),
			(async () => {
				oauthConfig = await getOAuthConfig(getAccessToken()).catch(() => null);
			})()
		]);

		const ldapConfig = await getLdapConfig(getAccessToken());
		ENABLE_LDAP = ldapConfig.ENABLE_LDAP;

		await tick();
		savedConfig = structuredClone(settings);
	});
</script>

<form class="flex h-full flex-col justify-between text-sm" on:submit|preventDefault={submitHandler}>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if adminConfig !== null}
			<AdminSettingSection
				title={$i18n.t('settings.admin.authentication.sections.userAccess.title')}
				first
			>
				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.defaultUserRole.label')}
					description={$i18n.t('settings.admin.authentication.defaultUserRole.description')}
					let:labelId
				>
					<SettingsSelect
						id={`${labelId}-control`}
						bind:value={adminConfig.DEFAULT_USER_ROLE}
						placeholder={$i18n.t('Select a role')}
					>
						<option value="pending">{$i18n.t('pending')}</option>
						<option value="user">{$i18n.t('user')}</option>
						<option value="admin">{$i18n.t('admin')}</option>
					</SettingsSelect>
				</AdminSettingRow>

				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.defaultGroup.label')}
					description={$i18n.t('settings.admin.authentication.defaultGroup.description')}
					let:labelId
				>
					<SettingsSelect
						id={`${labelId}-control`}
						bind:value={adminConfig.DEFAULT_GROUP_ID}
						placeholder={$i18n.t('Select a group')}
					>
						<option value={''}>{$i18n.t('None')}</option>
						{#each groups as group}
							<option value={group.id}>{group.name}</option>
						{/each}
					</SettingsSelect>
				</AdminSettingRow>

				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.loginForm.label')}
					description={$i18n.t('settings.admin.authentication.loginForm.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_LOGIN_FORM} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if adminConfig.ENABLE_LOGIN_FORM}
					<AdminSettingRow
						label={$i18n.t('settings.admin.authentication.passwordChangeForm.label')}
						description={$i18n.t('settings.admin.authentication.passwordChangeForm.description')}
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_PASSWORD_CHANGE_FORM}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
				{/if}

				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.newSignUps.label')}
					description={$i18n.t('settings.admin.authentication.newSignUps.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_SIGNUP} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.apiKeys.label')}
					description={$i18n.t('settings.admin.authentication.apiKeys.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_API_KEYS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if adminConfig?.ENABLE_API_KEYS}
					<AdminSettingRow
						label={$i18n.t('settings.admin.authentication.apiKeyEndpointRestrictions.label')}
						description={$i18n.t(
							'settings.admin.authentication.apiKeyEndpointRestrictions.description'
						)}
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_API_KEYS_ENDPOINT_RESTRICTIONS}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>

					{#if adminConfig?.ENABLE_API_KEYS_ENDPOINT_RESTRICTIONS}
						<AdminSettingField
							label={$i18n.t('settings.admin.authentication.allowedEndpoints.label')}
							description={$i18n.t('settings.admin.authentication.allowedEndpoints.description')}
							forId="api-keys-allowed-endpoints"
						>
							<input
								id="api-keys-allowed-endpoints"
								class={inputClass}
								type="text"
								placeholder={`e.g.) /api/v1/messages, /api/v1/channels`}
								bind:value={adminConfig.API_KEYS_ALLOWED_ENDPOINTS}
							/>
							<a
								href="https://docs.openwebui.com/reference/api"
								target="_blank"
								class="mt-1 block text-[0.6875rem] text-base-400 underline hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							>
								{$i18n.t('To learn more about available endpoints, visit our documentation.')}
							</a>
						</AdminSettingField>
					{/if}
				{/if}

				<AdminSettingField
					label={$i18n.t('settings.admin.authentication.browserSessionMaxAge.label')}
					description={$i18n.t('settings.admin.authentication.browserSessionMaxAge.description')}
					forId="browser-session-max-age"
				>
					<input
						id="browser-session-max-age"
						class={inputClass}
						type="text"
						placeholder="4w"
						bind:value={adminConfig.BROWSER_SESSION_MAX_AGE}
					/>
				</AdminSettingField>

				<AdminSettingRow
					label={$i18n.t('Require reauthentication')}
					description={$i18n.t(
						'Ask users to confirm their identity before sensitive actions such as creating API keys or signing in on a new device.'
					)}
					let:labelId
				>
					<Switch
						bind:state={adminConfig.ENABLE_REAUTHENTICATION}
						ariaLabelledbyId={labelId}
						on:change={({ detail: enabled }) => {
							if (!enabled && savedConfig) {
								adminConfig.REAUTHENTICATION_MAX_AGE = savedConfig.REAUTHENTICATION_MAX_AGE;
							}
						}}
					/>
				</AdminSettingRow>

				{#if adminConfig.ENABLE_REAUTHENTICATION}
					<AdminSettingField
						label={$i18n.t('Reauthentication window')}
						description={$i18n.t(
							'How long a verified sign-in counts for sensitive actions. Enter a duration such as 5m or 1h.'
						)}
						forId="reauthentication-max-age"
					>
						<input
							id="reauthentication-max-age"
							class={inputClass}
							type="text"
							placeholder="5m"
							bind:value={adminConfig.REAUTHENTICATION_MAX_AGE}
						/>
					</AdminSettingField>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Multi-factor authentication')}>
				<AdminSettingRow let:labelId label={$i18n.t('Require an authenticator for all users')}>
					<Switch
						ariaLabelledbyId={labelId}
						bind:state={adminConfig.ENABLE_MFA}
						ariaLabel={$i18n.t('Require an authenticator for all users')}
					/>
				</AdminSettingRow>
				<p class="-mt-0.5 text-[0.6875rem] leading-4 text-base-500 dark:text-base-400">
					{$i18n.t('Changes sign out all devices. Users enroll on their next sign-in.')}
				</p>
				{#if adminConfig.ENABLE_MFA}
					<AdminSettingRow
						let:labelId
						label={$i18n.t('Allow OAuth sign-in without an authenticator')}
						><Switch
							ariaLabelledbyId={labelId}
							bind:state={adminConfig.MFA_ALLOW_OAUTH_BYPASS}
							ariaLabel={$i18n.t('Allow OAuth sign-in without an authenticator')}
						/></AdminSettingRow
					>
					<AdminSettingRow
						let:labelId
						label={$i18n.t('Allow trusted-header sign-in without an authenticator')}
						><Switch
							ariaLabelledbyId={labelId}
							bind:state={adminConfig.MFA_ALLOW_TRUSTED_HEADER_BYPASS}
							ariaLabel={$i18n.t('Allow trusted-header sign-in without an authenticator')}
						/></AdminSettingRow
					>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection
				title={$i18n.t('settings.admin.authentication.sections.pendingAccounts.title')}
			>
				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.adminDetails.label')}
					description={$i18n.t('settings.admin.authentication.adminDetails.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.SHOW_ADMIN_DETAILS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if adminConfig.SHOW_ADMIN_DETAILS}
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.adminContactEmail.label')}
						description={$i18n.t('settings.admin.authentication.adminContactEmail.description')}
						forId="admin-contact-email"
					>
						<input
							id="admin-contact-email"
							class={inputClass}
							type="email"
							placeholder={$i18n.t('Leave empty to use first admin user')}
							bind:value={adminConfig.ADMIN_EMAIL}
						/>
					</AdminSettingField>
				{/if}

				<AdminSettingField
					forId="pending-user-overlay-title"
					label={$i18n.t('settings.admin.authentication.pendingUserOverlayTitle.label')}
					description={$i18n.t('settings.admin.authentication.pendingUserOverlayTitle.description')}
				>
					<Textarea
						id="pending-user-overlay-title"
						className={textareaClass}
						placeholder={$i18n.t(
							'Enter a title for the pending user info overlay. Leave empty for default.'
						)}
						bind:value={adminConfig.PENDING_USER_OVERLAY_TITLE}
						maxSize={200}
					/>
				</AdminSettingField>

				<AdminSettingField
					forId="pending-user-overlay-content"
					label={$i18n.t('settings.admin.authentication.pendingUserOverlayContent.label')}
					description={$i18n.t(
						'settings.admin.authentication.pendingUserOverlayContent.description'
					)}
				>
					<Textarea
						id="pending-user-overlay-content"
						className={textareaClass}
						placeholder={$i18n.t(
							'Enter content for the pending user info overlay. Leave empty for default.'
						)}
						bind:value={adminConfig.PENDING_USER_OVERLAY_CONTENT}
						maxSize={200}
					/>
				</AdminSettingField>
			</AdminSettingSection>
		{/if}

		<AdminSettingSection title={$i18n.t('settings.admin.authentication.sections.ldap.title')}>
			<AdminSettingRow
				label={$i18n.t('settings.admin.authentication.ldap.label')}
				description={$i18n.t('settings.admin.authentication.ldap.description')}
				let:labelId
			>
				<Switch bind:state={ENABLE_LDAP} ariaLabelledbyId={labelId} />
			</AdminSettingRow>

			{#if ENABLE_LDAP}
				<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.label.label')}
						description={$i18n.t('settings.admin.authentication.label.description')}
						forId="ldap-label"
					>
						<input
							id="ldap-label"
							class={inputClass}
							required
							placeholder={$i18n.t('Enter server label')}
							bind:value={LDAP_SERVER.label}
						/>
					</AdminSettingField>
				</div>

				<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.host.label')}
						description={$i18n.t('settings.admin.authentication.host.description')}
						forId="ldap-host"
					>
						<input
							id="ldap-host"
							class={inputClass}
							required
							placeholder={$i18n.t('Enter server host')}
							bind:value={LDAP_SERVER.host}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.port.label')}
						description={$i18n.t('settings.admin.authentication.port.description')}
						forId="port"
					>
						<Tooltip
							placement="top-start"
							content={$i18n.t('Default to 389 or 636 if TLS is enabled')}
							className="w-full"
						>
							<input
								id="port"
								class={inputClass}
								type="number"
								placeholder={$i18n.t('Enter server port')}
								bind:value={LDAP_SERVER.port}
							/>
						</Tooltip>
					</AdminSettingField>
				</div>

				<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.applicationDn.label')}
						description={$i18n.t('settings.admin.authentication.applicationDn.description')}
						forId="ldap-application-dn"
					>
						<Tooltip
							content={$i18n.t('The Application Account DN you bind with for search')}
							placement="top-start"
						>
							<input
								id="ldap-application-dn"
								class={inputClass}
								placeholder={$i18n.t('Enter Application DN')}
								bind:value={LDAP_SERVER.app_dn}
							/>
						</Tooltip>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.applicationDnPassword.label')}
						description={$i18n.t('settings.admin.authentication.applicationDnPassword.description')}
					>
						<SensitiveInput
							variant="settings"
							placeholder={$i18n.t('Enter Application DN Password')}
							required={false}
							bind:value={LDAP_SERVER.app_dn_password}
						/>
					</AdminSettingField>
				</div>

				<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.attributeForMail.label')}
						description={$i18n.t('settings.admin.authentication.attributeForMail.description')}
						forId="ldap-attribute-for-mail"
					>
						<Tooltip
							content={$i18n.t(
								'The LDAP attribute that maps to the mail that users use to sign in.'
							)}
							placement="top-start"
						>
							<input
								id="ldap-attribute-for-mail"
								class={inputClass}
								required
								placeholder={$i18n.t('Example: mail')}
								bind:value={LDAP_SERVER.attribute_for_mail}
							/>
						</Tooltip>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.attributeForUsername.label')}
						description={$i18n.t('settings.admin.authentication.attributeForUsername.description')}
						forId="ldap-attribute-for-username"
					>
						<Tooltip
							content={$i18n.t(
								'The LDAP attribute that maps to the username that users use to sign in.'
							)}
							placement="top-start"
						>
							<input
								id="ldap-attribute-for-username"
								class={inputClass}
								required
								placeholder={$i18n.t('Example: sAMAccountName or uid or userPrincipalName')}
								bind:value={LDAP_SERVER.attribute_for_username}
							/>
						</Tooltip>
					</AdminSettingField>
				</div>

				<AdminSettingField
					label={$i18n.t('settings.admin.authentication.defaultEmailDomain.label')}
					description={$i18n.t('settings.admin.authentication.defaultEmailDomain.description')}
					forId="ldap-default-email-domain"
				>
					<input
						id="ldap-default-email-domain"
						class={inputClass}
						placeholder="example.com"
						bind:value={LDAP_SERVER.default_email_domain}
					/>
				</AdminSettingField>

				<AdminSettingField
					label={$i18n.t('settings.admin.authentication.searchBase.label')}
					description={$i18n.t('settings.admin.authentication.searchBase.description')}
					forId="ldap-search-base"
				>
					<Tooltip content={$i18n.t('The base to search for users')} placement="top-start">
						<input
							id="ldap-search-base"
							class={inputClass}
							required
							placeholder={$i18n.t('Example: ou=users,dc=foo,dc=example')}
							bind:value={LDAP_SERVER.search_base}
						/>
					</Tooltip>
				</AdminSettingField>

				<AdminSettingField
					label={$i18n.t('settings.admin.authentication.searchFilters.label')}
					description={$i18n.t('settings.admin.authentication.searchFilters.description')}
					forId="ldap-search-filters"
				>
					<input
						id="ldap-search-filters"
						class={inputClass}
						placeholder={$i18n.t('Example: (objectClass=inetOrgPerson)')}
						bind:value={LDAP_SERVER.search_filters}
					/>
					<a
						class="mt-1 block text-[0.6875rem] text-base-400 underline hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
						href="https://ldap.com/ldap-filters/"
						target="_blank"
					>
						{$i18n.t('Click here for filter guides.')}
					</a>
				</AdminSettingField>

				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.tls.label')}
					description={$i18n.t('settings.admin.authentication.tls.description')}
					let:labelId
				>
					<Switch bind:state={LDAP_SERVER.use_tls} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if LDAP_SERVER.use_tls}
					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.certificatePath.label')}
						description={$i18n.t('settings.admin.authentication.certificatePath.description')}
						forId="ldap-certificate-path"
					>
						<input
							id="ldap-certificate-path"
							class={inputClass}
							placeholder={$i18n.t('Enter certificate path')}
							bind:value={LDAP_SERVER.certificate_path}
						/>
					</AdminSettingField>

					<AdminSettingRow
						label={$i18n.t('settings.admin.authentication.validateCertificate.label')}
						description={$i18n.t('settings.admin.authentication.validateCertificate.description')}
						let:labelId
					>
						<Switch bind:state={LDAP_SERVER.validate_cert} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.ciphers.label')}
						description={$i18n.t('settings.admin.authentication.ciphers.description')}
						forId="ldap-ciphers"
					>
						<Tooltip content={$i18n.t('Default to ALL')} placement="top-start">
							<input
								id="ldap-ciphers"
								class={inputClass}
								placeholder={$i18n.t('Example: ALL')}
								bind:value={LDAP_SERVER.ciphers}
							/>
						</Tooltip>
					</AdminSettingField>
				{/if}

				<!-- LICENSE covers this Open WebUI wordmark.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
				<AdminSettingRow
					label={$i18n.t('settings.admin.authentication.enableGroupManagement.label')}
					description={$i18n.t('settings.admin.authentication.enableGroupManagement.description')}
					let:labelId
				>
					<Switch bind:state={LDAP_SERVER.enable_group_management} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if LDAP_SERVER.enable_group_management}
					<AdminSettingRow
						label={$i18n.t('settings.admin.authentication.enableGroupCreation.label')}
						description={$i18n.t('settings.admin.authentication.enableGroupCreation.description')}
						let:labelId
					>
						<Switch bind:state={LDAP_SERVER.enable_group_creation} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.authentication.groupAttribute.label')}
						description={$i18n.t('settings.admin.authentication.groupAttribute.description')}
						forId="ldap-group-attribute"
					>
						<Tooltip content={$i18n.t('Default to memberOf')} placement="top-start">
							<input
								id="ldap-group-attribute"
								class={inputClass}
								placeholder="memberOf"
								bind:value={LDAP_SERVER.attribute_for_groups}
							/>
						</Tooltip>
					</AdminSettingField>
				{/if}
			{/if}
		</AdminSettingSection>

		{#if oauthConfig}
			<AdminSettingSection
				title={$i18n.t('settings.admin.authentication.sections.oauthOidc.title')}
			>
				{#if !oauthEditable}
					<div
						class="rounded-lg bg-yellow-500/10 px-2 py-1.5 text-[0.6875rem] text-yellow-700 dark:text-yellow-200"
					>
						{$i18n.t(
							'These settings are read from environment variables and cannot be edited here while {{ENV_VAR}} is disabled.',
							{ ENV_VAR: 'ENABLE_OAUTH_PERSISTENT_CONFIG' }
						)}
					</div>
				{/if}

				<fieldset
					class="flex min-w-0 flex-col gap-2 disabled:cursor-not-allowed disabled:opacity-75"
					disabled={!oauthEditable}
				>
					<AdminSettingRow
						label={$i18n.t('settings.admin.authentication.oauthOidc.label')}
						description={$i18n.t('settings.admin.authentication.oauthOidc.description')}
						let:labelId
					>
						<Switch bind:state={oauthConfig.ENABLE_OAUTH} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					{#if oauthConfig.ENABLE_OAUTH}
						<p class="text-xs text-base-500 dark:text-base-400">
							{$i18n.t(
								'Restart all Open WebUI instances to apply changes to the provider connection settings.'
							)}
						</p>
						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.providerName.label')}
								description={$i18n.t('settings.admin.authentication.providerName.description')}
								forId="oauth-provider-name"
							>
								<input
									id="oauth-provider-name"
									class={inputClass}
									placeholder="SSO"
									bind:value={oauthConfig.OAUTH_PROVIDER_NAME}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.providerUrl.label')}
								description={$i18n.t('settings.admin.authentication.providerUrl.description')}
								forId="oauth-provider-url"
							>
								<input
									id="oauth-provider-url"
									class={inputClass}
									placeholder="https://accounts.google.com/.well-known/openid-configuration"
									bind:value={oauthConfig.OPENID_PROVIDER_URL}
								/>
							</AdminSettingField>
						</div>

						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.clientId.label')}
								description={$i18n.t('settings.admin.authentication.clientId.description')}
								forId="oauth-client-id"
							>
								<input
									id="oauth-client-id"
									class={inputClass}
									placeholder={$i18n.t('Enter Client ID')}
									bind:value={oauthConfig.OAUTH_CLIENT_ID}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.clientSecret.label')}
								description={$i18n.t('settings.admin.authentication.clientSecret.description')}
							>
								<SensitiveInput
									variant="settings"
									placeholder={$i18n.t('Enter Client Secret')}
									required={false}
									bind:value={oauthConfig.OAUTH_CLIENT_SECRET}
								/>
							</AdminSettingField>
						</div>

						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.redirectUri.label')}
								description={$i18n.t('settings.admin.authentication.redirectUri.description')}
								forId="oauth-redirect-uri"
							>
								<input
									id="oauth-redirect-uri"
									class={inputClass}
									placeholder={$i18n.t('Enter Redirect URI')}
									bind:value={oauthConfig.OPENID_REDIRECT_URI}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.scopes.label')}
								description={$i18n.t('settings.admin.authentication.scopes.description')}
								forId="oauth-scopes"
							>
								<input
									id="oauth-scopes"
									class={inputClass}
									placeholder="openid email profile"
									bind:value={oauthConfig.OAUTH_SCOPES}
								/>
							</AdminSettingField>
						</div>

						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.emailClaim.label')}
								description={$i18n.t('settings.admin.authentication.emailClaim.description')}
								forId="oauth-email-claim"
							>
								<input
									id="oauth-email-claim"
									class={inputClass}
									placeholder="email"
									bind:value={oauthConfig.OAUTH_EMAIL_CLAIM}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.usernameClaim.label')}
								description={$i18n.t('settings.admin.authentication.usernameClaim.description')}
								forId="oauth-username-claim"
							>
								<input
									id="oauth-username-claim"
									class={inputClass}
									placeholder="name"
									bind:value={oauthConfig.OAUTH_USERNAME_CLAIM}
								/>
							</AdminSettingField>
						</div>

						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.pictureClaim.label')}
								description={$i18n.t('settings.admin.authentication.pictureClaim.description')}
								forId="oauth-picture-claim"
							>
								<input
									id="oauth-picture-claim"
									class={inputClass}
									placeholder="picture"
									bind:value={oauthConfig.OAUTH_PICTURE_CLAIM}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.subClaim.label')}
								description={$i18n.t('settings.admin.authentication.subClaim.description')}
								forId="oauth-sub-claim"
							>
								<input
									id="oauth-sub-claim"
									class={inputClass}
									placeholder="sub"
									bind:value={oauthConfig.OAUTH_SUB_CLAIM}
								/>
							</AdminSettingField>
						</div>

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.oauthSignup.label')}
							description={$i18n.t('settings.admin.authentication.oauthSignup.description')}
							let:labelId
						>
							<Switch bind:state={oauthConfig.ENABLE_OAUTH_SIGNUP} ariaLabelledbyId={labelId} />
						</AdminSettingRow>

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.mergeAccountsByEmail.label')}
							description={$i18n.t(
								'settings.admin.authentication.mergeAccountsByEmail.description'
							)}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.OAUTH_MERGE_ACCOUNTS_BY_EMAIL}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.autoRedirect.label')}
							description={$i18n.t('settings.admin.authentication.autoRedirect.description')}
							let:labelId
						>
							<Switch bind:state={oauthConfig.OAUTH_AUTO_REDIRECT} ariaLabelledbyId={labelId} />
						</AdminSettingRow>

						<AdminSettingField
							label={$i18n.t('settings.admin.authentication.allowedDomains.label')}
							description={$i18n.t('settings.admin.authentication.allowedDomains.description')}
							forId="oauth-allowed-domains"
						>
							<input
								id="oauth-allowed-domains"
								class={inputClass}
								placeholder={$i18n.t('* (all domains)')}
								bind:value={oauthConfig.OAUTH_ALLOWED_DOMAINS}
							/>
						</AdminSettingField>

						<!-- LICENSE covers this Open WebUI wordmark.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.roleMapping.label')}
							description={$i18n.t('settings.admin.authentication.roleMapping.description')}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.ENABLE_OAUTH_ROLE_MANAGEMENT}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>

						{#if oauthConfig.ENABLE_OAUTH_ROLE_MANAGEMENT}
							<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
								<AdminSettingField
									label={$i18n.t('settings.admin.authentication.rolesClaim.label')}
									description={$i18n.t('settings.admin.authentication.rolesClaim.description')}
									forId="oauth-roles-claim"
								>
									<input
										id="oauth-roles-claim"
										class={inputClass}
										placeholder="roles"
										bind:value={oauthConfig.OAUTH_ROLES_CLAIM}
									/>
								</AdminSettingField>

								<AdminSettingField
									label={$i18n.t('settings.admin.authentication.adminRoles.label')}
									description={$i18n.t('settings.admin.authentication.adminRoles.description')}
									forId="oauth-admin-roles"
								>
									<input
										id="oauth-admin-roles"
										class={inputClass}
										placeholder="admin"
										bind:value={oauthConfig.OAUTH_ADMIN_ROLES}
									/>
								</AdminSettingField>
							</div>

							<AdminSettingField
								label={$i18n.t('settings.admin.authentication.allowedRoles.label')}
								description={$i18n.t('settings.admin.authentication.allowedRoles.description')}
								forId="oauth-allowed-roles"
							>
								<input
									id="oauth-allowed-roles"
									class={inputClass}
									placeholder="*"
									bind:value={oauthConfig.OAUTH_ALLOWED_ROLES}
								/>
							</AdminSettingField>
						{/if}

						<!-- LICENSE covers this Open WebUI wordmark.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.enableOauthGroupManagement.label')}
							description={$i18n.t(
								'settings.admin.authentication.enableOauthGroupManagement.description'
							)}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.ENABLE_OAUTH_GROUP_MANAGEMENT}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>

						{#if oauthConfig.ENABLE_OAUTH_GROUP_MANAGEMENT}
							<AdminSettingRow
								label={$i18n.t('settings.admin.authentication.enableOauthGroupCreation.label')}
								description={$i18n.t(
									'settings.admin.authentication.enableOauthGroupCreation.description'
								)}
								let:labelId
							>
								<Switch
									bind:state={oauthConfig.ENABLE_OAUTH_GROUP_CREATION}
									ariaLabelledbyId={labelId}
								/>
							</AdminSettingRow>

							<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
								<AdminSettingField
									label={$i18n.t('settings.admin.authentication.groupClaim.label')}
									description={$i18n.t('settings.admin.authentication.groupClaim.description')}
									forId="oauth-group-claim"
								>
									<input
										id="oauth-group-claim"
										class={inputClass}
										placeholder="groups"
										bind:value={oauthConfig.OAUTH_GROUP_CLAIM}
									/>
								</AdminSettingField>

								<AdminSettingField
									label={$i18n.t('settings.admin.authentication.blockedGroups.label')}
									description={$i18n.t('settings.admin.authentication.blockedGroups.description')}
									forId="oauth-blocked-groups"
								>
									<input
										id="oauth-blocked-groups"
										class={inputClass}
										placeholder={$i18n.t('Comma-separated group names')}
										bind:value={oauthConfig.OAUTH_BLOCKED_GROUPS}
									/>
								</AdminSettingField>
							</div>
						{/if}

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.updateEmail.label')}
							description={$i18n.t('settings.admin.authentication.updateEmail.description')}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.OAUTH_UPDATE_EMAIL_ON_LOGIN}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.updateName.label')}
							description={$i18n.t('settings.admin.authentication.updateName.description')}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.OAUTH_UPDATE_NAME_ON_LOGIN}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>

						<AdminSettingRow
							label={$i18n.t('settings.admin.authentication.updatePicture.label')}
							description={$i18n.t('settings.admin.authentication.updatePicture.description')}
							let:labelId
						>
							<Switch
								bind:state={oauthConfig.OAUTH_UPDATE_PICTURE_ON_LOGIN}
								ariaLabelledbyId={labelId}
							/>
						</AdminSettingRow>
					{/if}
				</fieldset>
			</AdminSettingSection>
		{/if}
	</div>

	<div class="flex justify-end pt-3 text-sm font-normal">
		<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} {sensitiveKeys} />
	</div>
</form>
