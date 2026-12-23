<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { v4 as uuidv4 } from 'uuid';
	import Modal from '$lib/components/common/Modal.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import AccessButton from '$lib/components/common/AccessButton.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import UserSettingSection from '$lib/components/chat/Settings/UserSettingSection.svelte';
	import UserSettingRow from '$lib/components/chat/Settings/UserSettingRow.svelte';
	import UserSettingField from '$lib/components/chat/Settings/UserSettingField.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import ArrowPath from '$lib/components/icons/ArrowPath.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import ModelSettingsLabel from '$lib/components/workspace/Models/ModelSettingsLabel.svelte';
	import AccessControl from '$lib/components/workspace/common/AccessControl.svelte';
	import {
		templatesApi,
		getMachines,
		resolveMachineTarget,
		type MachineTarget
	} from '$lib/apis/machines';
	import { machines, user } from '$lib/stores';
	import MachineSettingsModal from './MachineSettingsModal.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import Stop from '$lib/components/icons/Stop.svelte';
	import Play from '$lib/components/icons/Play.svelte';
	import MachineFilesModal from './MachineFilesModal.svelte';
	import { withListFocus } from '$lib/utils/listFocus';

	/** Edits one machine, or creates one when `machineId` is null. */
	export let show = true;
	export let machineId: string | null = null;
	/** Connections the user may create machines on. */
	export let connections: { id: string; name: string }[] = [];
	export let onCreate: (id: string) => Promise<void> = async () => {};

	const i18n = getContext<any>('i18n');
	// Dynamic keys for i18next-parser.
	// $i18n.t('Each person gets their own instance.')
	// $i18n.t('Each chat gets its own instance.')
	// $i18n.t('Each model gets its own instance.')
	// $i18n.t('All chats share one instance.')
	// $i18n.t('Restart {{name}}?')
	// $i18n.t('Running work stops and the instance starts again. Files are kept.')
	// $i18n.t('Stop {{name}}?')
	// $i18n.t('Running work stops. Files are kept, and the instance starts again when it is next used.')
	// $i18n.t('The instance and its files are deleted.')
	// $i18n.t('Restarting...')
	// $i18n.t('Starting...')
	// $i18n.t('Deleting...')
	const path = (id: string) => `/${encodeURIComponent(id)}`;
	const connectionOf = (id: string) => id.slice('template:'.length, id.lastIndexOf(':'));

	// '' is no scope (switch off): one instance for everyone with access.
	const scopes = [
		{ value: 'user', label: 'User', hint: 'Each person gets their own instance.' },
		{ value: 'chat', label: 'Chat', hint: 'Each chat gets its own instance.' },
		{ value: 'model', label: 'Model', hint: 'Each model gets its own instance.' }
	];
	// Open Terminal reads these at start-up; the dialog gives them their own fields.
	const START_DIR = 'OPEN_TERMINAL_START_DIR';
	const SETUP_SCRIPT = 'OPEN_TERMINAL_SETUP_SCRIPT';
	const defaultImages = ['latest', 'agents', 'cuda', 'slim', 'alpine', 'openshift'].map(
		(tag) => `ghcr.io/open-webui/open-terminal:${tag}`
	);

	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const textareaClass =
		'w-full resize-y rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 font-mono text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0';
	const item =
		'select-none flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] hover:bg-base-50/40 dark:hover:bg-base-800/40 transition';

	type InstanceAction = 'restart' | 'stop' | 'start' | 'delete';

	let busy = false;
	let loading = !!machineId;
	let error = '';
	let connectionId = connections[0]?.id ?? '';
	let name = '';
	let scope = '';
	let image = '';
	let cpu = '';
	let memory = '';
	let storage = '';
	let network = '';
	let env: { key: string; value: string }[] = [];
	let envListElement: HTMLDivElement;
	let startDir = '';
	let setupScript = '';
	let showAdvanced = false;
	let status: any = null;
	let instances: any[] = [];
	let accessGrants: any[] = [];
	let showAccess = false;
	let confirmation: {
		title: string;
		message: string;
		label: string;
		run: () => Promise<void>;
	} | null = null;
	let showConfirm = false;
	// Instance actions in flight, by instance id. Kept apart from `busy` so a restart shows on its
	// own row instead of on Save, and doesn't lock the form or the other instances.
	let pending: Record<string, InstanceAction> = {};

	$: serverId = machineId ? connectionOf(machineId) : connectionId;
	$: loadStatus(serverId);
	$: images = (status?.allowed_images ?? '')
		.split(',')
		.map((value: string) => value.trim())
		.filter((value: string) => value && !value.includes('*'));
	$: scopeLocked = !!machineId && instances.length > 0;
	$: cpuMessage = cpuError(cpu, status?.max_cpu);
	$: memoryMessage = sizeError(memory, status?.max_memory);
	$: storageMessage = sizeError(storage, status?.max_storage);
	$: invalid = !!(cpuMessage || memoryMessage || storageMessage);
	$: summary = [
		startDir.trim(),
		setupScript.trim() && $i18n.t('Setup script'),
		image && image.split(':').pop(),
		cpu && `${cpu} CPU`,
		memory,
		storage,
		network,
		env.some((row) => row.key.trim()) &&
			$i18n.t('{{count}} variables', { count: env.filter((row) => row.key.trim()).length })
	]
		.filter(Boolean)
		.join(' · ');

	async function loadStatus(id: string) {
		status = null;
		if (!id) return;
		status = await templatesApi(`/connections/${encodeURIComponent(id)}/status`).catch(() => null);
	}

	const units: Record<string, number> = {
		'': 1,
		k: 1e3,
		m: 1e6,
		g: 1e9,
		t: 1e12,
		ki: 2 ** 10,
		mi: 2 ** 20,
		gi: 2 ** 30,
		ti: 2 ** 40
	};
	const bytes = (value: string) => {
		const match = /^(\d+(?:\.\d+)?)\s*([kmgt]i?)?b?$/i.exec(value.trim());
		return match ? Number(match[1]) * units[(match[2] ?? '').toLowerCase()] : null;
	};
	const limit = (max?: string | null) => (max ? $i18n.t('Up to {{max}}.', { max }) : '');
	function cpuError(value: string, max?: string | null) {
		if (!value.trim()) return '';
		const amount = Number(value);
		if (!Number.isFinite(amount) || amount <= 0) return $i18n.t('Enter a number, like 2.');
		return max && amount > Number(max) ? $i18n.t('Maximum is {{max}}.', { max }) : '';
	}
	function sizeError(value: string, max?: string | null) {
		if (!value.trim()) return '';
		const amount = bytes(value);
		if (amount === null) return $i18n.t('Enter a size, like 2Gi.');
		const cap = max ? bytes(max) : null;
		return cap !== null && amount > cap ? $i18n.t('Maximum is {{max}}.', { max }) : '';
	}

	async function run(work: () => Promise<void>) {
		busy = true;
		error = '';
		try {
			await work();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const refreshServers = async () => machines.set(await getMachines(getAccessToken()));

	async function loadInstances() {
		if (machineId) instances = await templatesApi(`${path(machineId)}/instances`);
	}

	async function load() {
		if (!machineId) return;
		// The form fills from the machine alone; instances and access load beside it.
		const [template, grants] = await Promise.all([
			templatesApi(path(machineId)),
			templatesApi(`${path(machineId)}/access`).catch(() => []),
			loadInstances().catch(() => (instances = []))
		]);
		const data = template?.data ?? {};
		name = data.name ?? '';
		scope = data.scope ?? '';
		image = data.image ?? '';
		cpu = data.cpu_limit ?? '';
		memory = data.memory_limit ?? '';
		storage = data.storage ?? '';
		network = data.network_profile ?? '';
		const { [START_DIR]: start, [SETUP_SCRIPT]: script, ...variables } = data.env ?? {};
		startDir = start ?? '';
		setupScript = script ?? '';
		env = Object.entries(variables).map(([key, value]) => ({ key, value: String(value) }));
		accessGrants = grants;
	}

	function payload() {
		const variables: Record<string, string> = Object.fromEntries(
			env
				.filter((row) => row.key.trim() && ![START_DIR, SETUP_SCRIPT].includes(row.key.trim()))
				.map((row) => [row.key.trim(), row.value])
		);
		if (startDir.trim()) variables[START_DIR] = startDir.trim();
		if (setupScript.trim()) variables[SETUP_SCRIPT] = setupScript;
		return {
			name: name.trim(),
			scope: scope || null,
			image: image.trim() || null,
			cpu_limit: cpu.trim() || null,
			memory_limit: memory.trim() || null,
			storage: storage.trim() || null,
			network_profile: network.trim() || null,
			env: Object.keys(variables).length ? variables : null
		};
	}

	async function save() {
		if (invalid) return;
		await run(async () => {
			const data = payload();
			if (!data.name) throw new Error($i18n.t('Enter a name.'));
			if (machineId) {
				await templatesApi(path(machineId), 'PATCH', data);
				await refreshServers();
			} else {
				const row = await templatesApi('', 'POST', {
					id: uuidv4(),
					connection_id: connectionId,
					data
				});
				await refreshServers();
				await onCreate(row.machine_id);
			}
			show = false;
		});
	}

	async function saveAccess() {
		if (!machineId) return;
		busy = true;
		try {
			await templatesApi(`${path(machineId)}/access`, 'POST', { access_grants: accessGrants });
			toast.success($i18n.t('Saved'));
		} catch (e) {
			toast.error(`${e}`);
			accessGrants = await templatesApi(`${path(machineId)}/access`).catch(() => accessGrants);
		} finally {
			busy = false;
		}
	}

	function confirm(title: string, message: string, label: string, work: () => Promise<void>) {
		confirmation = { title, message, label, run: work };
		showConfirm = true;
	}

	function instanceName(instance: any) {
		const kind = (instance.context_id ?? '').split(':')[0];
		if (kind === 'default') return name || $i18n.t('Machine');
		if (kind === 'chat') return instance.label ?? $i18n.t('Deleted chat');
		if (kind === 'user') return instance.label ?? $i18n.t('Deleted user');
		return instance.label ?? instance.context_id;
	}

	let info: { target: MachineTarget; label: string } | null = null;
	let files: { target: MachineTarget; label: string } | null = null;
	// Listing instances takes write access to the machine's connection, which also opens any of them.
	// Only running instances offer Settings and files: Terminals won't start one for System info.
	function instanceTarget(instance: any) {
		if (!machineId || instance.status !== 'running') return null;
		const context = instance.context ?? {};
		return resolveMachineTarget(machineId, $machines ?? [], getAccessToken() ?? '', {
			userId: context.user_id ?? null,
			chatId: context.chat_id ?? null,
			modelId: context.model_id ?? null
		});
	}

	const instanceCopy = {
		restart: [
			'Restart {{name}}?',
			'Running work stops and the instance starts again. Files are kept.',
			'Restart'
		],
		stop: [
			'Stop {{name}}?',
			'Running work stops. Files are kept, and the instance starts again when it is next used.',
			'Stop'
		],
		delete: ['Delete {{name}}?', 'The instance and its files are deleted.', 'Delete']
	};

	const pendingCopy: Record<InstanceAction, string> = {
		restart: 'Restarting...',
		stop: 'Stopping...',
		start: 'Starting...',
		delete: 'Deleting...'
	};

	async function sendInstanceAction(instance: any, action: InstanceAction) {
		pending = { ...pending, [instance.id]: action };
		try {
			await templatesApi(
				`${path(machineId!)}/${action === 'delete' ? 'instance' : action}`,
				action === 'delete' ? 'DELETE' : 'POST',
				instance.context ?? {}
			);
		} catch (e) {
			toast.error(`${instanceName(instance)}: ${e instanceof Error ? e.message : e}`);
		} finally {
			await loadInstances().catch(() => {});
			const { [instance.id]: _, ...rest } = pending;
			pending = rest;
		}
	}

	function instanceAction(instance: any, action: InstanceAction) {
		// Starting changes nothing that is running, so it needs no confirmation.
		if (action === 'start') return sendInstanceAction(instance, action);
		const [heading, message, button] = instanceCopy[action];
		confirm(
			$i18n.t(heading, { name: instanceName(instance) }),
			$i18n.t(message),
			$i18n.t(button),
			() => sendInstanceAction(instance, action)
		);
	}

	function deleteMachine() {
		confirm(
			$i18n.t('Delete {{name}}?', { name }),
			instances.length
				? $i18n.t('This deletes {{count}} instances and their files.', { count: instances.length })
				: $i18n.t('This machine is deleted.'),
			$i18n.t('Delete'),
			() =>
				run(async () => {
					await templatesApi(path(machineId!), 'DELETE');
					await refreshServers();
					show = false;
				})
		);
	}

	onMount(() => {
		if (machineId) run(load).finally(() => (loading = false));
	});
</script>

<Modal
	bind:show
	size="sm"
	ariaLabel={machineId ? $i18n.t('Machine settings') : $i18n.t('New machine')}
>
	<div class="text-base-900 dark:text-base-100">
		<div class="flex items-center justify-between gap-2 px-5 pb-2 pt-4">
			<h2 class="font-primary min-w-0 truncate text-sm font-medium">
				{machineId ? name || $i18n.t('Machine settings') : $i18n.t('New machine')}
			</h2>
			<div class="flex shrink-0 items-center gap-2">
				{#if machineId && !loading}
					<AccessButton
						disabled={busy}
						label={accessGrants.length ? $i18n.t('Shared') : $i18n.t('Private')}
						on:click={() => (showAccess = true)}
					/>
				{/if}
				<button
					type="button"
					class="self-center text-base-500 hover:text-base-900 dark:hover:text-base-100"
					on:click={() => (show = false)}
					aria-label={$i18n.t('Close')}><XMark className="size-4" /></button
				>
			</div>
		</div>

		{#if loading}
			<div class="flex justify-center py-10"><Spinner className="size-4" /></div>
		{:else}
			<form
				class="max-h-[min(40rem,80dvh)] overflow-y-auto px-5 pb-4"
				aria-busy={busy}
				on:submit|preventDefault={save}
			>
				{#if error}<p role="alert" class="mb-2 text-xs text-base-700 dark:text-base-300">
						{error}
					</p>{/if}

				<UserSettingSection first>
					<UserSettingField label={$i18n.t('Name')} forId="terminal-name">
						<input
							id="terminal-name"
							class={inputClass}
							bind:value={name}
							placeholder={$i18n.t('My machine')}
							required
						/>
					</UserSettingField>

					{#if !machineId && connections.length > 1}
						<UserSettingRow
							label={$i18n.t('Server')}
							description={$i18n.t('Choose the server that runs this machine.')}
							let:labelId
						>
							<SettingsSelect id={`${labelId}-control`} bind:value={connectionId}>
								{#each connections as connection}
									<option value={connection.id}>{connection.name}</option>
								{/each}
							</SettingsSelect>
						</UserSettingRow>
					{/if}

					<UserSettingRow
						description={scopeLocked
							? $i18n.t('Delete all instances to change this.')
							: $i18n.t(
									scopes.find((option) => option.value === scope)?.hint ??
										'All chats share one instance.'
								)}
						let:labelId
					>
						<ModelSettingsLabel
							slot="label"
							label={$i18n.t('Separate instances')}
							description={$i18n.t(
								'Give each person, chat, or model its own instance, with its own files and running programs. When off, everyone with access shares one instance.'
							)}
						/>
						<div class="flex items-center gap-2">
							{#if scope}
								<span class="-me-1 text-xs text-base-400 dark:text-base-500">{$i18n.t('per')}</span>
								<SettingsSelect
									bind:value={scope}
									ariaLabel={$i18n.t('Separate instance per')}
									disabled={scopeLocked || busy}
									selectClassName="!h-4 cursor-pointer !rounded-none !border-0 !bg-transparent !ps-0 !pe-6 !outline-none focus-visible:text-base-900 dark:!bg-transparent dark:focus-visible:text-base-0"
								>
									{#each scopes as option}
										<option value={option.value}>{$i18n.t(option.label)}</option>
									{/each}
								</SettingsSelect>
							{/if}
							<Switch
								ariaLabelledbyId={labelId}
								state={!!scope}
								disabled={scopeLocked || busy}
								on:change={(e) => (scope = e.detail ? 'user' : '')}
							/>
						</div>
					</UserSettingRow>
				</UserSettingSection>

				<div class="mt-1">
					<button
						type="button"
						class="grid w-full grid-cols-[7rem_minmax(0,1fr)_auto] items-center gap-2 rounded-md py-1.5 text-start text-xs font-normal focus-visible:outline focus-visible:outline-2 sm:grid-cols-[8rem_minmax(0,1fr)_auto]"
						aria-expanded={showAdvanced}
						on:click={() => (showAdvanced = !showAdvanced)}
					>
						<span class="text-base-600 dark:text-base-400"
							><ModelSettingsLabel
								label={$i18n.t('Advanced')}
								description={$i18n.t(
									'Image, resources, network, and environment variables. Unset values use the server defaults.'
								)}
							/></span
						>
						<span class="truncate text-base-900 dark:text-base-100">
							{summary || $i18n.t('Default')}
						</span>
						<ChevronRight
							className={`size-3 text-base-400 transition-transform ${showAdvanced ? 'rotate-90' : ''}`}
						/>
					</button>

					{#if showAdvanced}
						<div class="mb-2 mt-1 grid grid-cols-1 gap-x-3 gap-y-2.5 sm:grid-cols-2">
							<UserSettingField
								className="sm:col-span-2"
								label={$i18n.t('Start directory')}
								forId="terminal-start-dir"
								description={$i18n.t(
									'Where every chat, shell, and command starts. Must be inside the home folder.'
								)}
							>
								<input
									id="terminal-start-dir"
									class="{inputClass} font-mono"
									bind:value={startDir}
									placeholder="~"
								/>
							</UserSettingField>

							<UserSettingField
								className="sm:col-span-2"
								label={$i18n.t('Setup script')}
								forId="terminal-setup-script"
								description={$i18n.t(
									'Runs in the start directory each time the instance starts, before it is ready. Only the home folder is kept between restarts, so make it safe to run again.'
								)}
							>
								<textarea
									id="terminal-setup-script"
									class={textareaClass}
									rows="4"
									spellcheck="false"
									bind:value={setupScript}
									placeholder={'test -d app || git clone https://github.com/acme/app app\ncd app && npm install'}
								></textarea>
							</UserSettingField>

							<UserSettingField
								className="sm:col-span-2"
								label={$i18n.t('Image')}
								forId="terminal-image"
								description={$i18n.t('Container image used to run the machine.')}
							>
								<input
									id="terminal-image"
									list="terminal-image-options"
									class={inputClass}
									bind:value={image}
									placeholder={$i18n.t('Server default')}
								/>
								<datalist id="terminal-image-options">
									{#each images.length ? images : defaultImages as value}
										<option {value}></option>
									{/each}
								</datalist>
							</UserSettingField>

							<UserSettingField
								label={$i18n.t('CPU')}
								forId="terminal-cpu"
								description={cpuMessage ||
									[$i18n.t('CPU limit, for example 1 or 0.5.'), limit(status?.max_cpu)].join(' ')}
							>
								<input
									id="terminal-cpu"
									list="terminal-cpu-options"
									class={inputClass}
									bind:value={cpu}
									placeholder={$i18n.t('Server default')}
									aria-invalid={!!cpuMessage}
								/>
								<datalist id="terminal-cpu-options">
									{#each ['0.5', '1', '2', '4', '8'] as value}<option {value}></option>{/each}
								</datalist>
							</UserSettingField>

							<UserSettingField
								label={$i18n.t('Memory')}
								forId="terminal-memory"
								description={memoryMessage ||
									[$i18n.t('Memory limit, for example 2Gi.'), limit(status?.max_memory)].join(' ')}
							>
								<input
									id="terminal-memory"
									list="terminal-memory-options"
									class={inputClass}
									bind:value={memory}
									placeholder={$i18n.t('Server default')}
									aria-invalid={!!memoryMessage}
								/>
								<datalist id="terminal-memory-options">
									{#each ['512Mi', '1Gi', '2Gi', '4Gi', '8Gi', '16Gi'] as value}<option {value}
										></option>{/each}
								</datalist>
							</UserSettingField>

							<UserSettingField
								label={$i18n.t('Storage')}
								forId="terminal-storage"
								description={storageMessage ||
									[
										$i18n.t('Disk space for files, for example 10Gi.'),
										limit(status?.max_storage)
									].join(' ')}
							>
								<input
									id="terminal-storage"
									list="terminal-storage-options"
									class={inputClass}
									bind:value={storage}
									placeholder={$i18n.t('Server default')}
									aria-invalid={!!storageMessage}
								/>
								<datalist id="terminal-storage-options">
									{#each ['1Gi', '5Gi', '10Gi', '20Gi', '50Gi'] as value}<option {value}
										></option>{/each}
								</datalist>
							</UserSettingField>

							<UserSettingField
								label={$i18n.t('Network')}
								forId="terminal-network"
								description={$i18n.t('Network profile that controls outside access.')}
							>
								<input
									id="terminal-network"
									list="terminal-network-options"
									class={inputClass}
									bind:value={network}
									placeholder={$i18n.t('Server default')}
								/>
								<datalist id="terminal-network-options">
									{#each status?.network_profiles ?? [] as value}<option {value}></option>{/each}
								</datalist>
							</UserSettingField>

							<div bind:this={envListElement} class="sm:col-span-2">
								<div class="flex items-center justify-between">
									<span class="text-xs text-base-600 dark:text-base-400"
										>{$i18n.t('Environment variables')}</span
									>
									<button
										type="button"
										aria-label={$i18n.t('Add variable')}
										data-focus-fallback
										class="text-base-500 hover:text-base-900 dark:hover:text-base-0"
										on:click={() => (env = [...env, { key: '', value: '' }])}
										><Plus className="size-3.5" /></button
									>
								</div>
								{#each env as row, index}
									<div class="mt-1 flex items-center gap-1.5">
										<input
											class="{inputClass} font-mono"
											bind:value={row.key}
											placeholder="KEY"
											aria-label={$i18n.t('Variable name')}
										/>
										<input
											class={inputClass}
											bind:value={row.value}
											placeholder={$i18n.t('value')}
											aria-label={$i18n.t('Variable value')}
										/>
										<button
											type="button"
											aria-label={$i18n.t('Remove variable')}
											class="shrink-0 text-base-400 hover:text-base-900 dark:hover:text-base-0"
											data-focus-row={index}
											on:click={() =>
												withListFocus(envListElement, `${index}`, () => {
													env = env.filter((_, i) => i !== index);
												})}><XMark className="size-3.5" /></button
										>
									</div>
								{/each}
								<p class="mt-0.5 text-[0.6875rem] text-base-400 dark:text-base-600">
									{$i18n.t('Set when the instance starts.')}
								</p>
							</div>
						</div>
					{/if}
				</div>

				{#if machineId}
					<section class="mt-4 w-full">
						<div class="mb-0.5 flex items-center gap-1.5 text-xs text-base-600 dark:text-base-400">
							{$i18n.t('Instances')}
							<span class="text-base-400 dark:text-base-600">{instances.length}</span>
						</div>
						<div class="flex flex-col gap-1 py-1">
							{#each instances as instance (instance.id)}
								{@const title = instanceName(instance)}
								<div class="flex w-full items-center gap-1.5">
									<div class="min-w-0 flex-1 truncate text-xs text-base-700 dark:text-base-300">
										{title}{#if instance.user_name}<span class="text-base-400 dark:text-base-600">
												· {instance.user_name}</span
											>{/if}
									</div>
									<span class="flex shrink-0 items-center gap-1.5 text-xs text-base-500">
										{#if pending[instance.id]}
											{$i18n.t(pendingCopy[pending[instance.id]])}
											<Spinner className="size-3" />
										{:else}
											{instance.status === 'running' ? $i18n.t('Running') : $i18n.t('Stopped')}
										{/if}
									</span>
									<Dropdown align="end" closeOnSelect>
										<button
											type="button"
											class="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 hover:text-base-700 dark:hover:text-base-200"
											aria-label={$i18n.t('More options for {{name}}', { name: title })}
											disabled={busy || !!pending[instance.id]}
											><EllipsisHorizontal className="size-3.5" /></button
										>
										<div slot="content">
											<DropdownMenu className="min-w-40">
												{@const target = instanceTarget(instance)}
												{#if instance.status === 'running'}
													{#if target}
														<button
															type="button"
															class={item}
															on:click={() => (info = { target, label: title })}
															><SettingsAlt className="size-3.5" />{$i18n.t('Settings')}</button
														>
														<button
															type="button"
															class={item}
															on:click={() => (files = { target, label: title })}
															><Folder className="size-3.5" />{$i18n.t('View files')}</button
														>
													{/if}
													<button
														type="button"
														class={item}
														on:click={() => instanceAction(instance, 'restart')}
														><ArrowPath className="size-3.5" />{$i18n.t('Restart')}</button
													>
													<button
														type="button"
														class={item}
														on:click={() => instanceAction(instance, 'stop')}
														><Stop className="size-3.5" />{$i18n.t('Stop')}</button
													>
												{:else}
													<button
														type="button"
														class={item}
														on:click={() => instanceAction(instance, 'start')}
														><Play className="size-3.5" />{$i18n.t('Start')}</button
													>
												{/if}
												<hr class="border-base-50 dark:border-base-800/30 mx-1 my-0.5" />
												<button
													type="button"
													class={item}
													on:click={() => instanceAction(instance, 'delete')}
													><GarbageBin className="size-3.5" />{$i18n.t('Delete instance')}</button
												>
											</DropdownMenu>
										</div>
									</Dropdown>
								</div>
							{:else}
								<div class="text-xs text-base-400 dark:text-base-600">
									{$i18n.t('No instances yet. One starts the first time the machine is used.')}
								</div>
							{/each}
						</div>
					</section>
				{/if}

				<div class="flex items-center justify-between pt-4">
					<div>
						{#if machineId}
							<button
								type="button"
								class={actionButtonClass}
								disabled={busy}
								on:click={deleteMachine}>{$i18n.t('Delete machine')}</button
							>
						{/if}
					</div>
					<button
						type="submit"
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
						disabled={busy || invalid || (!machineId && !connectionId)}
					>
						{machineId ? $i18n.t('Save') : $i18n.t('Create')}
						{#if busy}<Spinner className="size-3" />{/if}
					</button>
				</div>
			</form>
		{/if}
	</div>
</Modal>

{#if showAccess}
	<Modal ariaLabel={`${$i18n.t('Access')}: ${name}`} size="sm" bind:show={showAccess}>
		<div>
			<div class=" flex justify-between dark:text-base-100 px-5 pt-3 pb-1">
				<div class=" text-sm self-center">
					{$i18n.t('Access')}: {name}
				</div>
				<button
					aria-label={$i18n.t('Close')}
					class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
					on:click={() => (showAccess = false)}
				>
					<XMark className={'size-4'} />
				</button>
			</div>

			<div class="w-full px-5 pb-4 dark:text-base-0" inert={busy} aria-busy={busy}>
				<AccessControl
					allowTeams={false}
					bind:accessGrants
					labels={{ private: $i18n.t('Restricted') }}
					onChange={saveAccess}
					accessRoles={['read']}
					sharePublic={$user?.role === 'admin'}
					shareOpen={false}
				>
					<p class="text-xs text-base-500 dark:text-base-400">
						{$i18n.t('People with access can run commands and see every file on this machine.')}
					</p>
				</AccessControl>
			</div>
		</div>
	</Modal>
{/if}

{#if info}
	{#key info}
		<MachineSettingsModal target={info.target} label={info.label} onClose={() => (info = null)} />
	{/key}
{/if}

{#if files}
	{#key files}
		<MachineFilesModal target={files.target} label={files.label} onClose={() => (files = null)} />
	{/key}
{/if}

<ConfirmDialog
	bind:show={showConfirm}
	title={confirmation?.title ?? ''}
	message={confirmation?.message ?? ''}
	confirmLabel={confirmation?.label}
	onConfirm={() => confirmation?.run()}
/>
