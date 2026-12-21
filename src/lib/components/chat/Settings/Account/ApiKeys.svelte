<script context="module" lang="ts">
	export const formatLocalDateInput = (d: Date = new Date()): string =>
		`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

	export const parseLocalEndOfDayEpoch = (dateStr: string): number | null => {
		const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr);
		if (!match) return null;
		const year = Number(match[1]);
		const month = Number(match[2]);
		const day = Number(match[3]);
		const localEnd = new Date(year, month - 1, day, 23, 59, 59, 999);
		if (
			localEnd.getFullYear() !== year ||
			localEnd.getMonth() !== month - 1 ||
			localEnd.getDate() !== day
		) {
			return null;
		}
		return Math.floor(localEnd.getTime() / 1000);
	};
</script>

<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import dayjs from 'dayjs';
	import localizedFormat from 'dayjs/plugin/localizedFormat';

	import {
		ApiKeysRequestError,
		createNamedAPIKey,
		deleteAPIKeyById,
		getAPIKeys,
		type ApiKeyRecord
	} from '$lib/apis/auths';
	import { getAccessToken } from '$lib/stores/session';
	import { copyToClipboard } from '$lib/utils';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';

	dayjs.extend(localizedFormat);

	export let visible = true;

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	type ExpiryPreset = '30d' | '90d' | '1y' | 'never' | 'custom';

	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 disabled:opacity-50 dark:text-base-500 dark:hover:text-base-0';
	const primaryButtonClass =
		'flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0';

	let keys: ApiKeyRecord[] = [];
	let loading = true;
	let loadError = '';

	let creating = false;
	let submitting = false;
	let newKeyName = '';
	let expiryPreset: ExpiryPreset = '90d';
	let customDate = '';

	let revealedKey = '';
	let revealedKeyId = '';
	let revealedKeyVisible = false;
	let revealedKeyCopied = false;
	let revealedInputEl: HTMLInputElement | null = null;
	let copyResetTimer: ReturnType<typeof setTimeout> | null = null;
	let mutationSeq = 0;

	let revokeTarget: ApiKeyRecord | null = null;
	let showRevokeConfirm = false;
	let revokingId: string | null = null;
	const revokedIds = new Set<string>();

	let nowSeconds = Math.floor(Date.now() / 1000);
	let ticker: ReturnType<typeof setInterval> | null = null;

	$: minDate = formatLocalDateInput(new Date(nowSeconds * 1000));

	const isKeyExpired = (k: ApiKeyRecord, now: number) =>
		k.is_expired || (k.expires_at !== null && k.expires_at <= now);

	$: expiryPresets = [
		{ id: '30d' as ExpiryPreset, label: $i18n.t('30d') },
		{ id: '90d' as ExpiryPreset, label: $i18n.t('90d') },
		{ id: '1y' as ExpiryPreset, label: $i18n.t('1y') },
		{ id: 'never' as ExpiryPreset, label: $i18n.t('Never') },
		{ id: 'custom' as ExpiryPreset, label: $i18n.t('Custom') }
	];

	const clearCopyTimer = () => {
		if (copyResetTimer !== null) {
			clearTimeout(copyResetTimer);
			copyResetTimer = null;
		}
	};

	const dismissRevealedKey = () => {
		clearCopyTimer();
		revealedKey = '';
		revealedKeyId = '';
		revealedKeyVisible = false;
		revealedKeyCopied = false;
	};

	// Scrub only when the section is hidden, so a key created while hiding can still be revealed once.
	let wasVisible = visible;
	$: {
		if (wasVisible && !visible && revealedKey) dismissRevealedKey();
		wasVisible = visible;
	}

	const resetCreateForm = () => {
		newKeyName = '';
		expiryPreset = '90d';
		customDate = '';
	};

	const toggleCreateForm = () => {
		if (creating) {
			creating = false;
			resetCreateForm();
		} else {
			resetCreateForm();
			creating = true;
		}
	};

	const resolveExpiresAt = (): number | null => {
		const nowSeconds = Math.floor(Date.now() / 1000);
		if (expiryPreset === '30d') return nowSeconds + 30 * 86400;
		if (expiryPreset === '90d') return nowSeconds + 90 * 86400;
		if (expiryPreset === '1y') return nowSeconds + 365 * 86400;
		if (expiryPreset === 'never') return null;

		if (!customDate) {
			throw new Error($i18n.t('Please select an expiration date.'));
		}
		const endOfDayEpoch = parseLocalEndOfDayEpoch(customDate);
		if (endOfDayEpoch === null) {
			throw new Error($i18n.t('Invalid expiration date.'));
		}
		if (endOfDayEpoch <= nowSeconds) {
			throw new Error($i18n.t('Expiration date must be in the future.'));
		}
		return endOfDayEpoch;
	};

	const formatExpiryDate = (expiresAt: number) =>
		dayjs(expiresAt * 1000)
			.locale($i18n.language)
			.format('ll');

	const isNotFoundError = (error: unknown) =>
		error instanceof ApiKeysRequestError && error.status === 404;

	const formatError = (error: unknown): string => {
		const raw = error instanceof ApiKeysRequestError ? error.detail : error;
		if (Array.isArray(raw)) {
			const msgs = raw
				.map((item) => (typeof item?.msg === 'string' ? item.msg : ''))
				.filter(Boolean)
				.join(' ');
			if (msgs) return msgs;
		}
		return error instanceof Error ? error.message : `${raw}`;
	};

	const loadKeys = async () => {
		loading = true;
		loadError = '';
		try {
			const seqAtStart = mutationSeq;
			const snapshot = await getAPIKeys(getAccessToken());
			if (seqAtStart !== mutationSeq) return await loadKeys();
			keys = snapshot;
		} catch (error) {
			loadError = formatError(error);
			toast.error(loadError);
		} finally {
			loading = false;
		}
	};

	const createKeyHandler = async () => {
		if (submitting) return;

		const trimmedName = newKeyName.trim();
		if (!trimmedName) {
			toast.error($i18n.t('Please enter a name for the API key.'));
			return;
		}

		let expiresAt: number | null;
		try {
			expiresAt = resolveExpiresAt();
		} catch (error) {
			toast.error(error instanceof Error ? error.message : `${error}`);
			return;
		}

		submitting = true;
		try {
			const created = await createNamedAPIKey(getAccessToken(), {
				name: trimmedName,
				expires_at: expiresAt
			});
			if (revokedIds.has(created.id)) {
				if (!destroyed) {
					creating = false;
					resetCreateForm();
				}
				return;
			}
			if (destroyed) {
				// Settings closed before the secret could be shown, so revoke the unseen key.
				const removed = await deleteAPIKeyById(getAccessToken(), created.id).catch((err) =>
					isNotFoundError(err)
				);
				if (!removed && !revokedIds.has(created.id)) {
					toast.error(
						$i18n.t('The key was not shown and could not be revoked. Revoke "{{name}}" manually.', {
							name: trimmedName
						})
					);
				}
				return;
			}
			const { api_key, ...record } = created;
			clearCopyTimer();
			revealedKeyCopied = false;
			revealedKeyVisible = false;
			revealSeen = false;
			revealedKey = api_key;
			revealedKeyId = created.id;
			mutationSeq += 1;
			keys = [record, ...keys.filter((item) => item.id !== record.id)];
			creating = false;
			resetCreateForm();
			toast.success($i18n.t('API Key created.'));
		} catch (error) {
			if (error instanceof DOMException && error.name === 'AbortError') return;
			toast.error(formatError(error));
		} finally {
			submitting = false;
		}
	};

	const copyRevealedKey = async () => {
		if (!revealedKey) return;
		const copiedKeyId = revealedKeyId;
		const copied = await copyToClipboard(revealedKey);
		if (copiedKeyId !== revealedKeyId) return;
		if (copied) {
			revealedKeyCopied = true;
			toast.success($i18n.t('Copied to clipboard'));
			clearCopyTimer();
			copyResetTimer = setTimeout(() => {
				revealedKeyCopied = false;
			}, 2000);
		} else {
			revealedKeyVisible = true;
			toast.error($i18n.t('Could not copy to clipboard'));
			setTimeout(() => {
				revealedInputEl?.focus();
				revealedInputEl?.select();
			}, 0);
		}
	};

	const openRevokeConfirm = (key: ApiKeyRecord) => {
		revokeTarget = key;
		showRevokeConfirm = true;
	};

	const revokeKeyHandler = async () => {
		if (!revokeTarget || revokingId !== null) return;
		const target = revokeTarget;
		revokeTarget = null;
		revokingId = target.id;
		try {
			const deleted = await deleteAPIKeyById(getAccessToken(), target.id, target.key_prefix);
			if (deleted) {
				revokedIds.add(target.id);
				if (target.id === revealedKeyId) dismissRevealedKey();
				mutationSeq += 1;
				keys = keys.filter((item) => item.id !== target.id);
				toast.success($i18n.t('API Key deleted.'));
			}
		} catch (error) {
			toast.error(formatError(error));
			await loadKeys();
		} finally {
			revokingId = null;
		}
	};

	onMount(() => {
		loadKeys();
		ticker = setInterval(() => {
			nowSeconds = Math.floor(Date.now() / 1000);
		}, 15000);
	});

	let destroyed = false;
	// Tracks whether the current secret was ever on screen, so an unseen key can be revoked on close.
	let revealSeen = false;
	$: if (visible && revealedKey) revealSeen = true;
	onDestroy(() => {
		destroyed = true;
		if (revealedKey && revealedKeyId && !revealSeen && !revokedIds.has(revealedKeyId)) {
			const unseenName = keys.find((k) => k.id === revealedKeyId)?.name ?? '';
			deleteAPIKeyById(getAccessToken(), revealedKeyId)
				.then((removed) => {
					if (!removed) throw new Error('not removed');
				})
				.catch((err) => {
					if (isNotFoundError(err)) return;
					toast.error(
						$i18n.t('The key was not shown and could not be revoked. Revoke "{{name}}" manually.', {
							name: unseenName
						})
					);
				});
		}
		dismissRevealedKey();
		if (ticker !== null) {
			clearInterval(ticker);
			ticker = null;
		}
	});
</script>

<div class="w-full">
	<div
		class="mb-1 flex items-center justify-between gap-2 text-xs text-base-600 dark:text-base-400"
	>
		<div class="flex min-w-0 items-center gap-1.5">
			<span>{$i18n.t('API Keys')}</span>
			<span class="text-base-400 dark:text-base-600">{keys.length}</span>
		</div>
		<button class={actionButtonClass} type="button" disabled={loading} on:click={toggleCreateForm}>
			{$i18n.t('Add')}
		</button>
	</div>

	{#if revealedKey}
		<div
			class="mb-2.5 rounded-lg border border-amber-500/30 bg-amber-50/50 p-2.5 dark:border-amber-500/20 dark:bg-amber-950/20"
		>
			<div class="mb-1.5 flex items-center justify-between gap-2">
				<p class="text-[0.6875rem] text-amber-700 dark:text-amber-300">
					{$i18n.t('Make sure to copy your API key now. You will not be able to see it again.')}
				</p>
				<button
					type="button"
					class="shrink-0 text-[0.6875rem] text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-0"
					on:click={dismissRevealedKey}
				>
					{$i18n.t('Dismiss')}
				</button>
			</div>

			<div class="flex items-center">
				<div
					class="relative flex h-7 flex-1 items-center rounded-lg border border-base-100/50 bg-base-50/40 px-2 transition-colors focus-within:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:focus-within:border-blue-500"
				>
					<label class="sr-only" for="revealed-api-key-input">{$i18n.t('API Key')}</label>
					<input
						id="revealed-api-key-input"
						form="api-keys-draft-form"
						bind:this={revealedInputEl}
						class="min-w-0 flex-1 bg-transparent text-xs text-base-700 outline-hidden dark:text-base-300 {revealedKeyVisible
							? ''
							: 'password'}"
						type="text"
						value={revealedKey}
						readonly
						autocomplete="off"
						spellcheck="false"
					/>
					<button
						class="min-w-6 bg-transparent ps-2 text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-300"
						type="button"
						aria-pressed={revealedKeyVisible}
						aria-label={$i18n.t('Make password visible in the user interface')}
						on:click={() => {
							revealedKeyVisible = !revealedKeyVisible;
						}}
					>
						{#if revealedKeyVisible}
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 16 16"
								fill="currentColor"
								aria-hidden="true"
								class="size-4"
							>
								<path
									fill-rule="evenodd"
									d="M3.28 2.22a.75.75 0 0 0-1.06 1.06l10.5 10.5a.75.75 0 1 0 1.06-1.06l-1.322-1.323a7.012 7.012 0 0 0 2.16-3.11.87.87 0 0 0 0-.567A7.003 7.003 0 0 0 4.82 3.76l-1.54-1.54Zm3.196 3.195 1.135 1.136A1.502 1.502 0 0 1 9.45 8.389l1.136 1.135a3 3 0 0 0-4.109-4.109Z"
									clip-rule="evenodd"
								/>
								<path
									d="m7.812 10.994 1.816 1.816A7.003 7.003 0 0 1 1.38 8.28a.87.87 0 0 1 0-.566 6.985 6.985 0 0 1 1.113-2.039l2.513 2.513a3 3 0 0 0 2.806 2.806Z"
								/>
							</svg>
						{:else}
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 16 16"
								fill="currentColor"
								class="size-4"
								aria-hidden="true"
							>
								<path d="M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z" />
								<path
									fill-rule="evenodd"
									d="M1.38 8.28a.87.87 0 0 1 0-.566 7.003 7.003 0 0 1 13.238.006.87.87 0 0 1 0 .566A7.003 7.003 0 0 1 1.379 8.28ZM11 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
									clip-rule="evenodd"
								/>
							</svg>
						{/if}
					</button>
				</div>

				<button
					type="button"
					class="ml-1.5 rounded-sm px-1.5 py-1 text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
					aria-label={$i18n.t('Copy API Key')}
					on:click={copyRevealedKey}
				>
					{#if revealedKeyCopied}
						<svg
							xmlns="http://www.w3.org/2000/svg"
							viewBox="0 0 20 20"
							fill="currentColor"
							class="h-4 w-4"
						>
							<path
								fill-rule="evenodd"
								d="M16.704 4.153a.75.75 0 01.143 1.052l-8 10.5a.75.75 0 01-1.127.075l-4.5-4.5a.75.75 0 011.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 011.05-.143z"
								clip-rule="evenodd"
							/>
						</svg>
					{:else}
						<svg
							xmlns="http://www.w3.org/2000/svg"
							viewBox="0 0 16 16"
							fill="currentColor"
							class="h-4 w-4"
						>
							<path
								fill-rule="evenodd"
								d="M11.986 3H12a2 2 0 0 1 2 2v6a2 2 0 0 1-1.5 1.937V7A2.5 2.5 0 0 0 10 4.5H4.063A2 2 0 0 1 6 3h.014A2.25 2.25 0 0 1 8.25 1h1.5a2.25 2.25 0 0 1 2.236 2ZM10.5 4v-.75a.75.75 0 0 0-.75-.75h-1.5a.75.75 0 0 0-.75.75V4h3Z"
								clip-rule="evenodd"
							/>
							<path
								fill-rule="evenodd"
								d="M3 6a1 1 0 0 0-1 1v7a1 1 0 0 0 1 1h7a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1H3Zm1.75 2.5a.75.75 0 0 0 0 1.5h3.5a.75.75 0 0 0 0-1.5h-3.5ZM4 11.75a.75.75 0 0 1 .75-.75h3.5a.75.75 0 0 1 0 1.5h-3.5a.75.75 0 0 1-.75-.75Z"
								clip-rule="evenodd"
							/>
						</svg>
					{/if}
				</button>
			</div>
		</div>
	{/if}

	{#if creating}
		<div
			class="mb-2.5 flex flex-col gap-2 rounded-lg border border-base-100/60 bg-base-50/30 p-2.5 dark:border-base-0/[0.06] dark:bg-base-0/[0.02]"
		>
			<div>
				<label
					for="new-api-key-name"
					class="mb-1 block text-[0.6875rem] text-base-500 dark:text-base-400"
				>
					{$i18n.t('Name')}
				</label>
				<input
					id="new-api-key-name"
					form="api-keys-draft-form"
					class={inputClass}
					type="text"
					bind:value={newKeyName}
					maxlength={100}
					disabled={submitting}
					placeholder={$i18n.t('Personal Bot, CI Pipeline')}
					on:keydown={(e) => {
						if (e.isComposing || e.keyCode === 229) return;
						if (e.key === 'Enter') {
							e.preventDefault();
							createKeyHandler();
						}
					}}
				/>
			</div>

			<div>
				<div class="mb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('Expiration')}
				</div>
				<div class="flex flex-wrap gap-1.5">
					{#each expiryPresets as preset (preset.id)}
						<button
							type="button"
							disabled={submitting}
							aria-pressed={expiryPreset === preset.id}
							class="rounded-md border px-2 py-1 text-[0.6875rem] transition-colors disabled:opacity-50 {expiryPreset ===
							preset.id
								? 'border-base-900 bg-base-900 text-base-0 dark:border-base-100 dark:bg-base-100 dark:text-base-900'
								: 'border-base-100/60 bg-base-50/40 text-base-600 hover:text-base-900 dark:border-base-0/[0.06] dark:bg-base-0/[0.03] dark:text-base-400 dark:hover:text-base-100'}"
							on:click={() => {
								expiryPreset = preset.id;
							}}
						>
							{preset.label}
						</button>
					{/each}
				</div>

				{#if expiryPreset === 'custom'}
					<input
						form="api-keys-draft-form"
						class="mt-1.5 {inputClass} dark:scheme-dark"
						type="date"
						min={minDate}
						aria-label={$i18n.t('Custom expiration date')}
						bind:value={customDate}
						disabled={submitting}
					/>
				{/if}
			</div>

			<div class="flex items-center justify-end gap-3 pt-0.5">
				<button
					type="button"
					class={actionButtonClass}
					disabled={submitting}
					on:click={toggleCreateForm}
				>
					{$i18n.t('Cancel')}
				</button>
				<button
					type="button"
					class={primaryButtonClass}
					disabled={submitting}
					on:click={createKeyHandler}
				>
					{$i18n.t('Create')}
				</button>
			</div>
		</div>
	{/if}

	{#if loadError}
		<div
			role="alert"
			class="flex items-center justify-between gap-2 py-1 text-xs text-red-500 dark:text-red-400"
		>
			<span class="truncate">{loadError}</span>
			<button
				type="button"
				class="shrink-0 font-medium underline hover:no-underline"
				disabled={loading || creating || submitting || revokingId !== null}
				on:click={loadKeys}
			>
				{$i18n.t('Retry')}
			</button>
		</div>
	{/if}

	{#if loading}
		<div class="flex items-center justify-center py-3">
			<Spinner className="size-4" />
		</div>
	{:else if keys.length === 0 && !loadError}
		<div class="py-1 text-xs text-base-400 dark:text-base-600">
			{$i18n.t('No API keys yet.')}
		</div>
	{:else if keys.length > 0}
		<div class="divide-y divide-base-100/60 dark:divide-base-0/[0.06]">
			{#each keys as key (key.id)}
				<div class="flex items-center justify-between gap-2 py-1.5 first:pt-0.5 last:pb-0.5">
					<div class="min-w-0 flex-1">
						<div class="truncate text-xs font-medium text-base-800 dark:text-base-200">
							<bdi>{key.name}</bdi>
						</div>
						<div
							class="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[0.6875rem] text-base-400 dark:text-base-500"
						>
							<span class="font-mono">{key.key_prefix}</span>
							<span aria-hidden="true">•</span>
							{#if isKeyExpired(key, nowSeconds)}
								<span class="text-red-500 dark:text-red-400">{$i18n.t('Expired')}</span>
							{:else if key.expires_at === null}
								<span>{$i18n.t('Never expires')}</span>
							{:else}
								<span>
									{$i18n.t('Expires {{date}}', { date: formatExpiryDate(key.expires_at) })}
								</span>
							{/if}
						</div>
					</div>

					<button
						type="button"
						class="shrink-0 text-xs text-red-500 transition-colors hover:text-red-600 disabled:opacity-50 dark:text-red-400 dark:hover:text-red-300"
						disabled={revokingId !== null}
						on:click={() => openRevokeConfirm(key)}
					>
						{$i18n.t('Revoke')}
					</button>
				</div>
			{/each}
		</div>
	{/if}
</div>

<ConfirmDialog
	bind:show={showRevokeConfirm}
	title={revokeTarget
		? $i18n.t('Revoke "{{name}}" ({{prefix}})?', {
				name: revokeTarget.name,
				prefix: revokeTarget.key_prefix
			})
		: $i18n.t('Revoke API Key?')}
	confirmLabel={$i18n.t('Revoke')}
	on:confirm={revokeKeyHandler}
	on:cancel={() => {
		revokeTarget = null;
	}}
>
	<div class="text-sm text-base-500">
		{$i18n.t('This will permanently revoke the API key.')}
	</div>
</ConfirmDialog>
