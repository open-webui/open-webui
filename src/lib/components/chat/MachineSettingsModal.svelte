<script lang="ts">
	import { getContext } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import Modal from '$lib/components/common/Modal.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import Activity from '$lib/components/icons/Activity.svelte';
	import Icon from './FileNav/Icon.svelte';
	import MachineSystemInfo from './MachineSystemInfo.svelte';
	import MachineSessions from './MachineSessions.svelte';
	import MachineGitAccounts from './MachineGitAccounts.svelte';
	import MachineGitIdentity from './MachineGitIdentity.svelte';

	export let target: MachineTarget;
	/** The machine's name, when the caller knows it. */
	export let label = '';
	export let tab: 'info' | 'sessions' | 'git' = 'info';
	/** For the Git accounts tab: a host name or clone URL to open on. */
	export let host = '';
	export let onClose: () => void;

	const i18n = getContext<any>('i18n');

	$: tabs = [
		{ id: 'info', name: $i18n.t('System info') },
		{ id: 'sessions', name: $i18n.t('Sessions') },
		{ id: 'git', name: $i18n.t('Git accounts') }
	] as const;
	$: current = tabs.find((item) => item.id === tab) ?? tabs[0];

	const tabButtonClass = (active: boolean) =>
		`flex items-center gap-1.5 h-7 px-2 md:w-full shrink-0 rounded-lg text-xs text-start transition-colors duration-75 ${
			active
				? 'font-medium text-base-900 dark:text-base-0 bg-base-50 dark:bg-base-0/[0.04]'
				: 'text-base-600 hover:text-base-700 dark:text-base-400 dark:hover:text-base-300'
		}`;
</script>

<Modal
	ariaLabel={label ? `${$i18n.t('Settings')}: ${label}` : $i18n.t('Settings')}
	size="lg"
	className="bg-base-0 dark:bg-base-900 rounded-3xl flex flex-col md:flex-row overflow-hidden md:h-[36rem] md:min-h-0 max-h-[calc(100dvh-1.5rem)]"
	onRequestClose={onClose}
>
	<nav
		class="shrink-0 min-w-0 md:min-h-0 flex flex-col border-b md:border-b-0 md:border-e border-base-100/30 dark:border-base-0/[0.02] md:w-[12rem]"
	>
		<div class="flex items-center gap-1 m-1 md:mb-0 shrink-0">
			<button
				class="flex flex-1 items-center gap-1.5 h-7 px-2 rounded-lg text-xs text-base-600 dark:text-base-500 hover:text-base-700 dark:hover:text-base-300 transition-colors duration-75"
				type="button"
				on:click={onClose}
			>
				<ChevronLeft className="size-3" strokeWidth="2" />
				<span>{$i18n.t('Back')}</span>
			</button>
		</div>
		<div
			role="tablist"
			aria-label={$i18n.t('Settings')}
			class="tabs scrollbar-none flex min-w-0 overflow-x-auto md:flex-col p-1 gap-px"
		>
			{#each tabs as item}
				<button
					role="tab"
					aria-selected={tab === item.id}
					class={tabButtonClass(tab === item.id)}
					on:click={() => (tab = item.id)}
				>
					{#if item.id === 'info'}<Activity className="size-3.5" strokeWidth="2" />
					{:else}<Icon
							name={item.id === 'sessions' ? 'terminal' : 'git-branch'}
							class="size-3.5"
						/>{/if}
					<span>{item.name}</span>
				</button>
			{/each}
		</div>
	</nav>

	<div class="flex-1 min-w-0 min-h-0 flex flex-col">
		<div class="flex shrink-0 items-center gap-1.5 dark:text-base-300 px-4 pt-3 pb-1">
			<div class="text-sm">{current.name}</div>
			{#if label}<div
					class="min-w-0 truncate text-xs text-base-500 dark:text-base-400"
					title={label}
				>
					{label}
				</div>{/if}
		</div>
		<div class="flex-1 min-h-0 overflow-y-auto">
			{#key tab}
				{#if tab === 'info'}
					<MachineSystemInfo {target} {label} />
				{:else if tab === 'sessions'}
					<MachineSessions {target} {label} {onClose} />
				{:else}
					<MachineGitAccounts {target} {host} />
					<MachineGitIdentity {target} />
				{/if}
			{/key}
		</div>
	</div>
</Modal>
