<script>
	import { onMount, getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { config, user } from '$lib/stores';

	import Dashboard from './Analytics/Dashboard.svelte';
	import Leaderboard from './Evaluations/Leaderboard.svelte';
	import Feedbacks from './Evaluations/Feedbacks.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Check from '$lib/components/icons/Check.svelte';

	const i18n = getContext('i18n');

	let loaded = false;

	// $i18n.t('Evaluations')
	// The view an address asks for, such as the leaderboard from the old Evaluations address.
	export let openView = '';

	// Usage analytics can be turned off; the arena leaderboard and feedback are always here.
	const usageEnabled = $config?.features?.enable_admin_analytics ?? true;
	let view = ['leaderboard', 'feedback'].includes(openView)
		? openView
		: usageEnabled
			? 'usage'
			: 'leaderboard';

	$: views = [
		...(usageEnabled ? [{ value: 'usage', label: $i18n.t('Analytics') }] : []),
		{ value: 'leaderboard', label: $i18n.t('Leaderboard') },
		{ value: 'feedback', label: $i18n.t('Feedback') }
	];

	onMount(async () => {
		if ($user?.role !== 'admin') {
			await goto('/');
		}
		loaded = true;
	});
</script>

{#if loaded}
	<div class="w-full h-full overflow-y-auto scrollbar-hover pe-1.5 pb-2">
		<!-- The page title picks the view. -->
		<svelte:component
			this={view === 'usage' ? Dashboard : view === 'leaderboard' ? Leaderboard : Feedbacks}
		>
			<svelte:fragment slot="title">
				<Select
					bind:value={view}
					items={views}
					triggerClass="flex items-center gap-1 bg-transparent text-sm font-normal text-base-900 dark:text-base-0"
					itemClass="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-lg bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100"
				>
					<svelte:fragment slot="trigger" let:selectedLabel>
						{selectedLabel}
						<ChevronDown className="size-3 text-base-400 dark:text-base-600" strokeWidth="2" />
					</svelte:fragment>

					<svelte:fragment slot="item" let:item let:selected>
						{item.label}
						<div class="ms-auto {selected ? '' : 'invisible'}">
							<Check className="size-3" />
						</div>
					</svelte:fragment>
				</Select>
			</svelte:fragment>
		</svelte:component>
	</div>
{/if}
