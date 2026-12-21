<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import {
		canEditParameters,
		canEditSystemPrompt as allowSystemPrompt,
		canUseApiKeys
	} from '$lib/utils/settings-access';
	import { toast } from 'svelte-sonner';
	import { onMount, getContext } from 'svelte';

	import { user, config, settings } from '$lib/stores';
	import { updateUserProfile, getSessionUser } from '$lib/apis/auths';
	import { getUserVariables, updateUserBanner, updateUserVariables } from '$lib/apis/users';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	import ApiKeys from './Account/ApiKeys.svelte';
	import UpdatePassword from './Account/UpdatePassword.svelte';
	import Mfa from './Account/Mfa.svelte';
	import { generateInitialsImage } from '$lib/utils';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import UserProfileBanner from './Account/UserProfileBanner.svelte';
	import UserProfileImage from './Account/UserProfileImage.svelte';
	import UserSettingField from './UserSettingField.svelte';
	import UserSettingRow from './UserSettingRow.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import UserSettingSection from './UserSettingSection.svelte';
	import AdvancedParams from './Advanced/AdvancedParams.svelte';
	import ModelSettingsSection from '$lib/components/workspace/Models/ModelSettingsSection.svelte';

	const i18n = getContext('i18n');

	export let saveHandler: () => void | Promise<void>;
	export let saveSettings: (updated: Record<string, unknown>) => void | Promise<void>;

	let profileImageUrl = $user?.profile_image_url ?? '';
	let savedBannerUrl: string | null = null;
	let bannerUrl: string | null = null;
	let bannerFile: File | null = null;
	let name = $user?.name ?? '';
	let bio = $user?.bio ?? '';

	let gender = $user?.gender ?? '';
	let _gender = ['', 'male', 'female'].includes(gender) ? gender : 'custom';
	let dateOfBirth = $user?.date_of_birth ?? '';

	let showAPIKeys = false;
	let hasShownAPIKeys = false;

	$: if (showAPIKeys) hasShownAPIKeys = true;

	let variableRows: { key: string; value: string }[] = [];
	let variableModalOpen = false;
	let variableFormIndex: number | null = null;
	let variableFormKey = '';
	let variableFormValue = '';

	const textareaClass =
		'w-full resize-y rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const variableValueClass =
		'w-full resize-none rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0';
	const variableRowClass = 'flex w-full items-center gap-1.5';
	const variableKeyRegex = /^[a-z][a-z0-9_]*$/;

	const setVariableRows = (variables = {}) => {
		variableRows = Object.entries(variables).map(([key, value]) => ({
			key,
			value: String(value ?? '')
		}));
	};

	const openVariableModal = (idx: number | null = null) => {
		const row = idx === null ? null : variableRows[idx];
		variableFormIndex = idx;
		variableFormKey = row?.key ?? '';
		variableFormValue = row?.value ?? '';
		variableModalOpen = true;
	};

	const removeVariable = (idx: number) => {
		variableRows = variableRows.filter((_, rowIdx) => rowIdx !== idx);
	};

	const saveVariableForm = () => {
		const key = variableFormKey.trim();

		if (!variableKeyRegex.test(key)) {
			toast.error($i18n.t('Variable keys must use lowercase snake case.'));
			return;
		}
		if (variableRows.some((row, idx) => idx !== variableFormIndex && row.key === key)) {
			toast.error($i18n.t('Variable keys must be unique.'));
			return;
		}

		const row = { key, value: variableFormValue ?? '' };
		variableRows =
			variableFormIndex === null
				? [...variableRows, row]
				: variableRows.map((current, idx) => (idx === variableFormIndex ? row : current));
		variableModalOpen = false;
	};

	const deleteVariableForm = () => {
		if (variableFormIndex !== null) {
			removeVariable(variableFormIndex);
		}
		variableModalOpen = false;
	};

	const getVariablesPayload = () => {
		const variables: Record<string, string> = {};
		for (const row of variableRows) {
			const key = row.key.trim();
			if (!key && !row.value) {
				continue;
			}
			if (!variableKeyRegex.test(key)) {
				throw $i18n.t('Variable keys must use lowercase snake case.');
			}
			if (Object.prototype.hasOwnProperty.call(variables, key)) {
				throw $i18n.t('Variable keys must be unique.');
			}
			variables[key] = row.value ?? '';
		}
		return variables;
	};

	const bannerSrc = (userId: string, url: string | null) =>
		url
			? `${WEBUI_API_BASE_URL}/users/${userId}/profile/banner?v=${encodeURIComponent(url)}`
			: null;

	const saveBanner = async () => {
		if (!bannerFile && bannerUrl === savedBannerUrl) return true;
		const res = await updateUserBanner(getAccessToken(), bannerFile).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!res) return false;
		savedBannerUrl = bannerUrl = bannerSrc($user?.id ?? '', res.profile_banner_image_url);
		bannerFile = null;
		return true;
	};

	// System prompt and model parameters, kept under the collapsed Advanced section.
	let system = '';
	const systemPromptTextareaClass =
		'w-full resize-y rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	let params = {
		// Advanced
		stream_response: null,
		stream_delta_chunk_size: null,
		compact_token_threshold: null,
		function_calling: null,
		reasoning_tags: null,
		seed: null,
		temperature: null,
		reasoning_effort: null,
		logit_bias: null,
		frequency_penalty: null,
		presence_penalty: null,
		repeat_penalty: null,
		repeat_last_n: null,
		mirostat: null,
		mirostat_eta: null,
		mirostat_tau: null,
		top_k: null,
		top_p: null,
		min_p: null,
		stop: null,
		tfs_z: null,
		num_ctx: null,
		num_batch: null,
		num_keep: null,
		max_tokens: null,
		use_mmap: null,
		use_mlock: null,
		num_thread: null,
		num_gpu: null,
		think: null,
		format: null,
		keep_alive: null
	};

	$: canEditSystemPrompt = allowSystemPrompt({ user: $user, config: $config });
	$: canEditParams = canEditParameters({ user: $user, config: $config });

	const saveAdvancedSettings = async () => {
		if (!canEditSystemPrompt && !canEditParams) return true;
		const updated: Record<string, unknown> = {};
		if (canEditSystemPrompt) {
			updated.system = system !== '' ? system : null;
		}
		if (canEditParams) {
			updated.params = {
				...$settings.params,
				stream_response: params.stream_response !== null ? params.stream_response : undefined,
				stream_delta_chunk_size:
					params.stream_delta_chunk_size !== null ? params.stream_delta_chunk_size : undefined,
				compact_token_threshold:
					params.compact_token_threshold !== null ? params.compact_token_threshold : undefined,
				function_calling: params.function_calling !== null ? params.function_calling : undefined,
				reasoning_tags: params.reasoning_tags !== null ? params.reasoning_tags : undefined,
				seed: (params.seed !== null ? params.seed : undefined) ?? undefined,
				stop: params.stop ? params.stop.split(',').filter((e) => e) : undefined,
				temperature: params.temperature !== null ? params.temperature : undefined,
				reasoning_effort: params.reasoning_effort !== null ? params.reasoning_effort : undefined,
				logit_bias: params.logit_bias !== null ? params.logit_bias : undefined,
				frequency_penalty: params.frequency_penalty !== null ? params.frequency_penalty : undefined,
				presence_penalty: params.presence_penalty !== null ? params.presence_penalty : undefined,
				repeat_penalty: params.repeat_penalty !== null ? params.repeat_penalty : undefined,
				repeat_last_n: params.repeat_last_n !== null ? params.repeat_last_n : undefined,
				mirostat: params.mirostat !== null ? params.mirostat : undefined,
				mirostat_eta: params.mirostat_eta !== null ? params.mirostat_eta : undefined,
				mirostat_tau: params.mirostat_tau !== null ? params.mirostat_tau : undefined,
				top_k: params.top_k !== null ? params.top_k : undefined,
				top_p: params.top_p !== null ? params.top_p : undefined,
				min_p: params.min_p !== null ? params.min_p : undefined,
				tfs_z: params.tfs_z !== null ? params.tfs_z : undefined,
				num_ctx: params.num_ctx !== null ? params.num_ctx : undefined,
				num_batch: params.num_batch !== null ? params.num_batch : undefined,
				num_keep: params.num_keep !== null ? params.num_keep : undefined,
				max_tokens: params.max_tokens !== null ? params.max_tokens : undefined,
				use_mmap: params.use_mmap !== null ? params.use_mmap : undefined,
				use_mlock: params.use_mlock !== null ? params.use_mlock : undefined,
				num_thread: params.num_thread !== null ? params.num_thread : undefined,
				num_gpu: params.num_gpu !== null ? params.num_gpu : undefined,
				think: params.think !== null ? params.think : undefined,
				keep_alive: params.keep_alive !== null ? params.keep_alive : undefined,
				format: params.format !== null ? params.format : undefined,
				custom_params:
					params.custom_params && Object.keys(params.custom_params).length > 0
						? params.custom_params
						: undefined
			};
		}
		try {
			await saveSettings(updated);
			return true;
		} catch {
			// The settings modal displays the save error; do not report success.
			return false;
		}
	};

	const submitHandler = async () => {
		let variables: Record<string, string>;
		try {
			variables = getVariablesPayload();
		} catch (error) {
			toast.error(`${error}`);
			return false;
		}

		if (name !== $user?.name) {
			if (profileImageUrl === generateInitialsImage($user?.name) || profileImageUrl === '') {
				profileImageUrl = generateInitialsImage(name);
			}
		}

		const updatedUser = await updateUserProfile(getAccessToken(), {
			name: name,
			profile_image_url: profileImageUrl,
			bio: bio ? bio : null,
			gender: gender ? gender : null,
			date_of_birth: dateOfBirth ? dateOfBirth : null
		}).catch((error) => {
			toast.error(`${error}`);
		});

		const bannerSaved = await saveBanner();

		const variablesRes = await updateUserVariables(getAccessToken(), variables).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (updatedUser && bannerSaved && variablesRes) {
			setVariableRows(variablesRes.variables ?? {});
			// Get Session User Info
			const sessionUser = await getSessionUser(getAccessToken()).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			await user.set(sessionUser);
			return true;
		}
		return false;
	};

	onMount(async () => {
		system = $settings.system ?? '';
		params = { ...params, ...$settings.params };
		params.stop = $settings?.params?.stop ? ($settings?.params?.stop ?? []).join(',') : null;

		// Fields edited while the account reloads keep the edit.
		const saved = { name, profileImageUrl, bio, gender, _gender, dateOfBirth };
		const user = await getSessionUser(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (user) {
			if (name === saved.name) name = user?.name ?? '';
			if (profileImageUrl === saved.profileImageUrl)
				profileImageUrl = user?.profile_image_url ?? '';
			savedBannerUrl = bannerUrl = bannerSrc(user.id, user?.profile_banner_image_url ?? null);
			if (bio === saved.bio) bio = user?.bio ?? '';

			if (gender === saved.gender && _gender === saved._gender) {
				gender = user?.gender ?? '';
				_gender = ['', 'male', 'female'].includes(gender) ? gender : 'custom';
			}

			if (dateOfBirth === saved.dateOfBirth) dateOfBirth = user?.date_of_birth ?? '';
		}

		const userVariables = await getUserVariables(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		setVariableRows(userVariables?.variables ?? {});
	});
</script>

<form
	id="tab-account"
	class="flex h-full flex-col text-sm"
	on:submit|preventDefault={async () => {
		const res = await submitHandler();

		if (res && (await saveAdvancedSettings())) {
			saveHandler();
		}
	}}
>
	<div class="flex-1 min-h-0 w-full overflow-y-auto scrollbar-hover pe-1.5">
		<UserSettingSection title={$i18n.t('settings.personal.account.sections.profile.title')} first>
			<UserProfileBanner bind:src={bannerUrl} bind:file={bannerFile}>
				<UserProfileImage
					bind:profileImageUrl
					user={$user}
					variant="account"
					displayName={$user?.name}
				/>
			</UserProfileBanner>

			<UserSettingField
				label={$i18n.t('settings.personal.account.name.label')}
				description={$i18n.t('settings.personal.account.name.description')}
			>
				<input
					class={inputClass}
					type="text"
					bind:value={name}
					autocomplete="name"
					aria-label={$i18n.t('settings.personal.account.name.label')}
					required
					placeholder={$i18n.t('Enter your name')}
				/>
			</UserSettingField>

			<UserSettingField
				label={$i18n.t('settings.personal.account.bio.label')}
				description={$i18n.t('settings.personal.account.bio.description')}
			>
				<Textarea
					className={textareaClass}
					minSize={60}
					bind:value={bio}
					ariaLabel={$i18n.t('settings.personal.account.bio.label')}
					placeholder={$i18n.t('Share your background and interests')}
				/>
			</UserSettingField>

			<UserSettingField
				label={$i18n.t('settings.personal.account.gender.label')}
				description={$i18n.t('settings.personal.account.gender.description')}
			>
				<SettingsSelect
					bind:value={_gender}
					autocomplete="sex"
					className="w-full"
					ariaLabel={$i18n.t('settings.personal.account.gender.label')}
					on:change={() => {
						console.log(_gender);

						if (_gender === 'custom') {
							// Handle custom gender input
							gender = '';
						} else {
							gender = _gender;
						}
					}}
				>
					<option value="" selected>{$i18n.t('Prefer not to say')}</option>
					<option value="male">{$i18n.t('Male')}</option>
					<option value="female">{$i18n.t('Female')}</option>
					<option value="custom">{$i18n.t('Custom')}</option>
				</SettingsSelect>

				{#if _gender === 'custom'}
					<input
						class="mt-1 {inputClass}"
						type="text"
						required
						aria-label={$i18n.t('Custom Gender')}
						placeholder={$i18n.t('Enter your gender')}
						bind:value={gender}
						autocomplete="sex"
					/>
				{/if}
			</UserSettingField>

			<UserSettingField
				label={$i18n.t('settings.personal.account.birthDate.label')}
				description={$i18n.t('settings.personal.account.birthDate.description')}
			>
				<input
					class="{inputClass} dark:scheme-dark"
					type="date"
					max={new Date().toISOString().slice(0, 10)}
					aria-label={$i18n.t('settings.personal.account.birthDate.label')}
					bind:value={dateOfBirth}
					autocomplete="bday"
				/>
			</UserSettingField>

			<ModelSettingsSection label={$i18n.t('Advanced')}>
				<div class="flex flex-col">
					{#if canEditSystemPrompt}
						<ModelSettingsSection
							label={$i18n.t('settings.personal.general.sections.systemPrompt.title')}
							description={$i18n.t('settings.personal.general.sections.systemPrompt.description')}
							summary={system.trim() || $i18n.t('Default')}
						>
							<Textarea
								bind:value={system}
								className={systemPromptTextareaClass}
								rows="4"
								placeholder={$i18n.t('Enter system prompt here')}
							/>
						</ModelSettingsSection>
					{/if}

					<!-- $i18n.t('settings.personal.general.modelParameters.label') -->
					{#if canEditParams}
						<ModelSettingsSection
							label={$i18n.t('settings.personal.general.sections.advancedParameters.title')}
							description={$i18n.t('settings.personal.general.modelParameters.description')}
						>
							<AdvancedParams
								admin={$user?.role === 'admin'}
								custom={true}
								layout="grid"
								bind:params
							/>
						</ModelSettingsSection>
					{/if}

					<ModelSettingsSection
						label={$i18n.t('User Variables')}
						summary={`${variableRows.length}`}
					>
						<div class="flex flex-col gap-1 py-1">
							{#each variableRows as row, idx}
								<div class={variableRowClass}>
									<div class="min-w-0 truncate font-mono text-xs text-base-700 dark:text-base-300">
										{row.key || $i18n.t('key_name')}
									</div>
									<div class="min-w-0 flex-1 truncate text-xs text-base-500 dark:text-base-400">
										{row.value || $i18n.t('Empty')}
									</div>
									<button
										class={actionButtonClass}
										type="button"
										on:click={() => openVariableModal(idx)}
									>
										{$i18n.t('Edit')}
									</button>
								</div>
							{/each}

							{#if variableRows.length === 0}
								<div class="text-xs text-base-500 dark:text-base-400">
									{$i18n.t('No user variables configured.')}
								</div>
							{/if}
						</div>

						<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Use these in model system prompts as {{example}}.', {
								example: '{{user.variables.key_name}}'
							})}
						</div>
						<div class="mt-1 flex justify-end">
							<button class={actionButtonClass} type="button" on:click={() => openVariableModal()}>
								{$i18n.t('Add')}
							</button>
						</div>
					</ModelSettingsSection>
				</div>
			</ModelSettingsSection>
		</UserSettingSection>

		{#if $config?.features.enable_login_form && $config?.features.enable_password_change_form}
			<UserSettingSection title={$i18n.t('settings.personal.account.sections.password.title')}>
				<UpdatePassword />
			</UserSettingSection>
		{/if}

		<Mfa />

		{#if canUseApiKeys({ user: $user, config: $config })}
			<UserSettingSection title={$i18n.t('settings.personal.account.sections.apiKeys.title')}>
				<UserSettingRow
					let:labelId
					description={$i18n.t('settings.personal.account.secrets.description')}
				>
					<span slot="label">{$i18n.t('settings.personal.account.secrets.label')}</span>
					<button
						id={`${labelId}-control`}
						class={actionButtonClass}
						type="button"
						aria-expanded={showAPIKeys}
						on:click={() => {
							showAPIKeys = !showAPIKeys;
						}}>{showAPIKeys ? $i18n.t('Hide') : $i18n.t('Show')}</button
					>
				</UserSettingRow>

				{#if hasShownAPIKeys}
					<div class={showAPIKeys ? 'flex flex-col gap-2' : 'hidden'}>
						<ApiKeys visible={showAPIKeys} />
					</div>
				{/if}
			</UserSettingSection>
		{/if}
	</div>

	<div class="shrink-0 flex w-full justify-end pt-3 text-sm font-normal">
		<button
			class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
			type="submit"
		>
			{$i18n.t('Save')}
		</button>
	</div>
</form>

<form id="api-keys-draft-form" class="hidden" aria-hidden="true" on:submit|preventDefault></form>

<Modal
	ariaLabel={variableFormIndex === null
		? $i18n.t('Add User Variable')
		: $i18n.t('Edit User Variable')}
	size="sm"
	bind:show={variableModalOpen}
>
	<form class="p-4" on:submit|preventDefault={saveVariableForm}>
		<h2 class="mb-3 text-sm font-medium text-base-900 dark:text-base-0">
			{variableFormIndex === null ? $i18n.t('Add User Variable') : $i18n.t('Edit User Variable')}
		</h2>

		<div class="mb-1 text-[0.625rem] text-base-500 dark:text-base-400">
			{$i18n.t('Key')}
		</div>
		<input
			class={inputClass}
			type="text"
			bind:value={variableFormKey}
			aria-label={$i18n.t('Variable key')}
			placeholder={$i18n.t('key_name')}
			autocomplete="off"
			spellcheck="false"
		/>

		<div class="mb-1 mt-3 text-[0.625rem] text-base-500 dark:text-base-400">
			{$i18n.t('Value')}
		</div>
		<Textarea
			className={variableValueClass}
			rows="6"
			minSize={132}
			bind:value={variableFormValue}
			ariaLabel={$i18n.t('Variable value')}
			placeholder={$i18n.t('Value')}
		/>

		<div class="mt-4 flex items-center justify-between gap-2">
			<div>
				{#if variableFormIndex !== null}
					<button
						class="text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
						type="button"
						on:click={deleteVariableForm}
					>
						{$i18n.t('Delete')}
					</button>
				{/if}
			</div>

			<div class="flex items-center gap-3">
				<button
					class="text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
					type="button"
					on:click={() => {
						variableModalOpen = false;
					}}
				>
					{$i18n.t('Cancel')}
				</button>
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
					type="submit"
				>
					{$i18n.t('Done')}
				</button>
			</div>
		</div>
	</form>
</Modal>
