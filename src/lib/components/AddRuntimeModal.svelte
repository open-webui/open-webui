<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { v4 as uuidv4 } from 'uuid';
	import Modal from '$lib/components/common/Modal.svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import ArrowUpRight from '$lib/components/icons/ArrowUpRight.svelte';
	import {
		createSSHKeypair,
		installSSHKey,
		parseSSHUrl,
		probeSSHMachine
	} from '$lib/apis/machines';
	import {
		installRuntime,
		probeRuntimes,
		type RuntimeOffer,
		type RuntimeTarget,
		type RuntimeType
	} from '$lib/apis/runtimes';
	import { settings, socket } from '$lib/stores';
	import { copyToClipboard } from '$lib/utils';

	const i18n = getContext<any>('i18n');

	export let show = false;

	let where: 'local' | 'ssh' = 'local';
	let url = '';
	let signIn: 'password' | 'key' | 'manual' = 'password';
	let password = '';
	let privateKey = '';
	let passphrase = '';
	let phase: 'form' | 'fingerprint' | 'authorize' | 'choose' | 'installing' = 'form';
	let hostKey: { host_key: string; fingerprint: string } | null = null;
	let keypair: { id: string; public_key: string } | null = null;
	let target: RuntimeTarget | null = null;
	let system = '';
	let offers: RuntimeOffer[] = [];
	let type: RuntimeType | null = null;
	let name = '';
	let port = '';
	let steps: string[] = [];
	let busy = false;
	let error = '';
	let stopListening: (() => void) | null = null;

	const input =
		'w-full min-w-0 bg-transparent py-0.5 text-sm text-base-900 outline-hidden placeholder:text-base-300 dark:text-base-100 dark:placeholder:text-base-700';
	const select =
		'min-w-0 bg-transparent pe-5 text-sm text-base-900 outline-hidden dark:text-base-100';
	const label = 'mb-0.5 block text-xs text-base-500';

	$: sshTarget = where === 'ssh' ? parseSSHUrl(url) : null;
	$: offer = offers.find((o) => o.type === type) ?? null;

	let initialized = false;
	$: if (show && !initialized) {
		where = 'local';
		url = '';
		signIn = 'password';
		phase = 'form';
		target = null;
		error = '';
		reset();
		initialized = true;
		checkLocal();
	}
	$: if (!show) {
		initialized = false;
		stopListening?.();
	}
	onDestroy(() => stopListening?.());

	function reset() {
		password = privateKey = passphrase = '';
		hostKey = keypair = null;
		system = '';
		offers = [];
		type = null;
		steps = [];
	}

	async function run(action: () => Promise<void>) {
		busy = true;
		error = '';
		try {
			await action();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const check = async (runtimeTarget: RuntimeTarget) => {
		const res = await probeRuntimes(getAccessToken(), runtimeTarget);
		target = runtimeTarget;
		system = res.system;
		offers = res.runtimes;
		const first = offers.find((o) => o.available);
		if (first) pick(first);
		phase = 'choose';
	};

	function pick(choice: RuntimeOffer) {
		type = choice.type;
		port = String(choice.port);
		name = where === 'ssh' && sshTarget ? `${choice.name} · ${sshTarget.host}` : choice.name;
	}

	const checkHost = () =>
		run(async () => {
			if (!sshTarget) throw new Error($i18n.t('Use ssh://user@host or ssh://user@host:port'));
			hostKey = await probeSSHMachine(getAccessToken(), sshTarget);
			phase = 'fingerprint';
		});

	const authorize = () =>
		run(async () => {
			if (!sshTarget || !hostKey) return;
			keypair ??= await createSSHKeypair(getAccessToken());
			if (phase === 'fingerprint') {
				if (signIn === 'manual') {
					phase = 'authorize';
					return;
				}
				try {
					await installSSHKey(getAccessToken(), {
						...sshTarget,
						host_key: hostKey.host_key,
						id: keypair.id,
						public_key: keypair.public_key,
						...(signIn === 'key' ? { private_key: privateKey, passphrase } : { password })
					});
				} catch (e) {
					phase = 'authorize';
					throw e;
				}
				password = privateKey = passphrase = '';
			}
			await check({ id: keypair.id, ssh: { ...sshTarget, host_key: hostKey.host_key } });
		});

	function install() {
		if (!target || !type) return;
		const runtimeTarget = target;
		phase = 'installing';
		steps = [];
		error = '';
		const request = installRuntime(getAccessToken(), {
			...runtimeTarget,
			type,
			name: name.trim(),
			port: Number(port)
		});
		const handler = (event: any) => {
			const data = event?.data;
			if (data?.type !== 'runtimes:progress' || data.id !== runtimeTarget.id) return;
			steps = [...steps.filter((step) => step !== data.step), data.step];
			if (data.step === 'error') {
				stop();
				error = data.message ?? $i18n.t('Installation failed');
				phase = 'choose';
			} else if (data.step === 'ready') {
				stop();
				toast.success($i18n.t('Runtime installed'));
				show = false;
			}
		};
		const stop = () => {
			$socket?.off('events', handler);
			stopListening = null;
		};
		$socket?.on('events', handler);
		stopListening = stop;
		request.catch((e) => {
			stop();
			error = e instanceof Error ? e.message : String(e);
			phase = 'choose';
		});
	}

	const newLocalId = () => `m_${uuidv4().replace(/-/g, '').slice(0, 8)}`;
	const checkLocal = () => run(() => check({ id: newLocalId() }));

	function submit() {
		if (phase === 'choose') return install();
		if (where === 'local') return checkLocal();
		if (phase === 'form') return checkHost();
		return authorize();
	}

	function stepLabel(step: string) {
		switch (step) {
			case 'connect':
				return $i18n.t('Connecting');
			case 'detect':
				return $i18n.t('Checking the computer');
			case 'install':
				return $i18n.t('Downloading');
			case 'configure':
				return $i18n.t('Configuring');
			case 'start':
				return $i18n.t('Starting');
			case 'model':
				return $i18n.t('Loading the model');
			default:
				return $i18n.t('Ready');
		}
	}

	const authorizeCommand = (publicKey: string) =>
		`mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '${publicKey}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`;
</script>

<Modal bind:show size="sm" ariaLabel={$i18n.t('Add Runtime')}>
	<div class="flex items-center justify-between px-4 pb-2 pt-3 dark:text-base-100">
		<h2 class="text-sm font-medium">{$i18n.t('Add Runtime')}</h2>
		<button
			type="button"
			class="shrink-0 self-center"
			on:click={() => (show = false)}
			aria-label={$i18n.t('Close')}><XMark className="size-4" /></button
		>
	</div>
	<form
		class="space-y-2 px-4 pb-4 text-base-900 dark:text-base-100"
		on:submit|preventDefault={submit}
	>
		{#if error}
			<p
				role="alert"
				class="whitespace-pre-wrap break-words text-sm text-base-700 dark:text-base-300"
			>
				{error}
			</p>
		{/if}

		<div class="flex items-center justify-between">
			<div id="runtime-where-label" class="text-xs text-base-500">{$i18n.t('Runs on')}</div>
			<button
				aria-labelledby="runtime-where-label runtime-where-state"
				type="button"
				class="text-xs text-base-700 disabled:opacity-60 dark:text-base-300"
				disabled={busy || !(phase === 'form' || (where === 'local' && phase === 'choose'))}
				on:click={() => {
					where = where === 'local' ? 'ssh' : 'local';
					phase = 'form';
					error = '';
					target = null;
					reset();
					if (where === 'local') checkLocal();
				}}
			>
				<span id="runtime-where-state"
					>{where === 'local' ? $i18n.t('This server') : $i18n.t('Remote')}</span
				>
			</button>
		</div>

		{#if where === 'local' && phase !== 'installing'}
			<p class="text-xs text-base-500">
				{$i18n.t('Runs beside Open WebUI. Only for a single Open WebUI instance.')}
			</p>
			{#if phase === 'form' && busy}
				<div class="flex items-center gap-1.5 text-xs text-base-500" aria-live="polite">
					<Spinner className="size-3" />
					{$i18n.t('Checking the computer')}
				</div>
			{/if}
		{/if}

		{#if where === 'ssh'}
			<div>
				<label for="runtime-url" class={label}>{$i18n.t('URL')}</label>
				<input
					id="runtime-url"
					class={input}
					bind:value={url}
					placeholder="ssh://user@host"
					required
					disabled={phase !== 'form'}
					autocomplete="off"
					spellcheck="false"
				/>
			</div>
			{#if phase === 'form'}
				<div>
					<label for="runtime-sign-in" class={label}>{$i18n.t('Sign in with')}</label>
					<div class="flex items-start gap-2">
						<select id="runtime-sign-in" class="{select} shrink-0 py-0.5" bind:value={signIn}>
							<option value="password">{$i18n.t('Password')}</option>
							<option value="key">{$i18n.t('Private key')}</option>
							<option value="manual">{$i18n.t('Add key myself')}</option>
						</select>
						<div class="min-w-0 flex-1">
							{#if signIn === 'password'}
								<SensitiveInput
									id="runtime-ssh-password"
									bind:value={password}
									placeholder={$i18n.t('SSH password')}
									required
								/>
							{:else if signIn === 'key'}
								<textarea
									class="{input} h-16 resize-none font-mono text-xs"
									bind:value={privateKey}
									placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
									aria-label={$i18n.t('Private key')}
									spellcheck="false"
									autocomplete="off"
									required
								></textarea>
								<SensitiveInput
									id="runtime-ssh-passphrase"
									bind:value={passphrase}
									placeholder={$i18n.t('Passphrase (if the key has one)')}
									required={false}
								/>
							{:else}
								<p class="py-0.5 text-xs text-base-500">
									{$i18n.t('You will get a command to run on the machine.')}
								</p>
							{/if}
						</div>
					</div>
					{#if signIn !== 'manual'}
						<p class="mt-1 text-xs text-base-500">
							{$i18n.t('Used once to authorize Open WebUI, never stored.')}
						</p>
					{/if}
				</div>
			{:else if phase === 'fingerprint' && hostKey}
				<div class="rounded-lg bg-base-50 p-2.5 text-xs dark:bg-base-850">
					<p class="text-base-600 dark:text-base-300">
						{$i18n.t('Confirm this is the machine you expect. Its host key fingerprint is:')}
					</p>
					<p class="mt-1 break-all font-mono">{hostKey.fingerprint}</p>
				</div>
			{:else if phase === 'authorize' && keypair}
				<div class="rounded-lg bg-base-50 p-2.5 text-xs dark:bg-base-850">
					<p class="text-base-600 dark:text-base-300">
						{$i18n.t('Run this on the machine as {{user}}, then continue:', {
							user: sshTarget?.username ?? ''
						})}
					</p>
					<pre
						class="mt-1.5 whitespace-pre-wrap break-all font-mono text-[0.6875rem]">{authorizeCommand(
							keypair.public_key
						)}</pre>
					<button
						type="button"
						class="mt-1.5 text-xs text-base-500 hover:text-base-800 hover:underline dark:hover:text-base-200"
						on:click={async () => {
							if (keypair && (await copyToClipboard(authorizeCommand(keypair.public_key))))
								toast.success($i18n.t('Copied to clipboard'));
						}}>{$i18n.t('Copy')}</button
					>
				</div>
			{/if}
		{/if}

		{#if phase === 'choose' || phase === 'installing'}
			<div>
				<div class="mb-1 flex items-baseline justify-between gap-2">
					<div class="text-xs text-base-500">{$i18n.t('Runtime')}</div>
					{#if system}
						<div class="truncate text-xs text-base-400 dark:text-base-500">{system}</div>
					{/if}
				</div>
				<div class="-mx-2 flex flex-col" role="radiogroup" aria-label={$i18n.t('Runtime')}>
					{#each offers as choice (choice.type)}
						{@const disabled = !choice.available || phase === 'installing'}
						<div
							role="radio"
							aria-checked={type === choice.type}
							aria-disabled={disabled}
							tabindex={disabled ? -1 : 0}
							class="flex w-full items-center gap-2 rounded-xl px-2 py-1.5 text-start text-xs transition {type ===
							choice.type
								? 'text-base-900 dark:text-base-100'
								: 'text-base-600 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'} {choice.available
								? ''
								: 'opacity-50'} {disabled ? 'cursor-default' : 'cursor-pointer'}"
							on:click={() => !disabled && pick(choice)}
							on:keydown={(e) => {
								if (!disabled && (e.key === 'Enter' || e.key === ' ')) {
									e.preventDefault();
									pick(choice);
								}
							}}
						>
							<span
								class="flex size-4 shrink-0 items-center justify-center rounded bg-base-100 text-[0.625rem] font-medium uppercase text-base-500 dark:bg-base-850 dark:text-base-400"
								aria-hidden="true">{choice.name.charAt(0)}</span
							>
							<span class="shrink-0">{choice.name}</span>
							<a
								href={choice.website}
								target="_blank"
								rel="noopener noreferrer"
								class="-ms-1 shrink-0 {($settings?.highContrastMode ?? false)
									? 'inline-flex -my-1.5 p-1.5'
									: ''} text-base-400 transition hover:text-base-900 dark:text-base-500 dark:hover:text-base-100"
								aria-label={$i18n.t('Website')}
								title={choice.website}
								on:click|stopPropagation><ArrowUpRight className="size-3" strokeWidth="2" /></a
							>
							<span class="min-w-0 flex-1 truncate text-base-400 dark:text-base-500">
								{choice.available ? (choice.build ?? '') : (choice.reason ?? '')}
							</span>
							{#if type === choice.type}<Check className="size-3.5 shrink-0" strokeWidth="2" />{/if}
						</div>
					{/each}
				</div>
			</div>

			{#if offer}
				<div>
					<label for="runtime-name" class={label}>{$i18n.t('Name')}</label>
					<input
						id="runtime-name"
						class={input}
						bind:value={name}
						disabled={phase === 'installing'}
					/>
				</div>
				<p class="text-xs text-base-500">
					{type === 'ollama'
						? $i18n.t('Pull models from Hugging Face once it is installed.')
						: $i18n.t(
								'Uses the models downloaded on this computer. Pull more from Hugging Face once it is installed.'
							)}
				</p>
				<Collapsible
					title={$i18n.t('Advanced')}
					buttonClassName="flex w-full py-1 text-xs text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
					chevronClassName="size-3.5"
					chevronStrokeWidth="2"
				>
					<div slot="content" class="mt-1 flex items-center gap-2 text-xs">
						<label for="runtime-port" class="shrink-0 text-base-500">{$i18n.t('Port')}</label>
						<input
							id="runtime-port"
							class="w-full min-w-0 bg-transparent py-0.5 font-mono text-xs text-base-900 outline-hidden dark:text-base-100"
							bind:value={port}
							inputmode="numeric"
							pattern={'\\d{1,5}'}
							disabled={phase === 'installing'}
						/>
					</div>
				</Collapsible>
			{/if}
		{/if}

		{#if phase === 'installing'}
			{@const step = steps[steps.length - 1]}
			<div
				class="flex items-center gap-1.5 text-xs text-base-700 dark:text-base-300"
				aria-live="polite"
			>
				<span class="flex size-3.5 items-center justify-center">
					{#if step === 'ready'}<Check className="size-3" strokeWidth="2.5" />{:else}<Spinner
							className="size-3"
						/>{/if}
				</span>
				{step ? stepLabel(step) : $i18n.t('Installing')}
			</div>
		{/if}

		<div class="flex items-center justify-between pt-3">
			<div>
				{#if where === 'ssh' && (phase === 'fingerprint' || phase === 'authorize' || phase === 'choose')}
					<button
						type="button"
						class="px-1 py-1.5 text-xs text-base-500 transition hover:text-base-700 hover:underline dark:text-base-400 dark:hover:text-base-200"
						disabled={busy}
						on:click={() => {
							phase = 'form';
							error = '';
							target = null;
							reset();
						}}>{$i18n.t('Back')}</button
					>
				{/if}
			</div>
			{#if !(where === 'local' && phase === 'form' && busy)}
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
					disabled={busy ||
						phase === 'installing' ||
						(phase === 'choose' && !offer) ||
						(where === 'ssh' && !url)}
				>
					{#if phase === 'choose'}
						{$i18n.t('Install')}
					{:else if phase === 'installing'}
						{$i18n.t('Installing')}
					{:else if phase === 'fingerprint'}
						{$i18n.t('Trust and continue')}
					{:else if phase === 'authorize'}
						{$i18n.t('Continue')}
					{:else}
						{$i18n.t('Check computer')}
					{/if}
					{#if busy}<Spinner className="size-3" />{/if}
				</button>
			{/if}
		</div>
	</form>
</Modal>
