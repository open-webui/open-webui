<script lang="ts">
	import { createEventDispatcher, getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';

	import { createCalendar, updateCalendar, type CalendarModel } from '$lib/apis/calendar';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;
	export let calendar: CalendarModel | null = null;

	let name = '';
	let color = '#3b82f6';
	let loading = false;
	let showDeleteConfirm = false;

	const PRESET_COLORS = [
		'#3b82f6', // blue
		'#ef4444', // red
		'#22c55e', // green
		'#f59e0b', // amber
		'#8b5cf6', // violet
		'#ec4899', // pink
		'#06b6d4', // cyan
		'#f97316' // orange
	];

	function reset() {
		name = calendar?.name ?? '';
		color = calendar?.color || '#3b82f6';
		loading = false;
	}

	$: if (show) reset();

	const submitHandler = async () => {
		if (!name.trim()) {
			toast.error($i18n.t('Name is required'));
			return;
		}

		loading = true;
		try {
			const form = { name: name.trim(), color };
			const result = calendar
				? await updateCalendar(localStorage.token, calendar.id, form)
				: await createCalendar(localStorage.token, form);
			if (result) {
				toast.success(calendar ? $i18n.t('Saved') : $i18n.t('Calendar created'));
				dispatch('created', result);
				show = false;
			}
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			loading = false;
		}
	};
</script>

<Modal ariaLabel={calendar ? $i18n.t('Edit') : $i18n.t('New Calendar')} size="sm" bind:show>
	<div>
		<!-- Header -->
		<div class="flex justify-between items-center dark:text-base-100 px-4 pt-3 pb-1">
			<h3 class="text-sm font-medium">{calendar ? $i18n.t('Edit') : $i18n.t('New Calendar')}</h3>
			<button
				class="self-center shrink-0 ml-2"
				aria-label={$i18n.t('Close')}
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		<!-- Form -->
		<div class="px-4 pb-2 flex flex-col gap-3">
			<!-- Name -->
			<div>
				<label for="calendar-name" class="block mb-1 text-xs text-base-500">{$i18n.t('Name')}</label
				>
				<input
					id="calendar-name"
					class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
					type="text"
					bind:value={name}
					placeholder={$i18n.t('Calendar name')}
					on:keydown={(e) => {
						if (e.isComposing || e.keyCode === 229) return;
						if (e.key === 'Enter') submitHandler();
					}}
				/>
			</div>

			<!-- Color -->
			<div>
				<div class="mb-1 text-xs text-base-500">{$i18n.t('Color')}</div>
				<div class="flex items-center gap-2 flex-wrap">
					{#each PRESET_COLORS as c}
						<button
							class="size-6 rounded-full transition-all border-2 {color === c
								? 'border-base-800 dark:border-base-0 scale-110'
								: 'border-transparent hover:scale-110'}"
							style="background-color: {c};"
							on:click={() => (color = c)}
							aria-label={c}
						/>
					{/each}

					<label
						class="size-6 rounded-full overflow-hidden cursor-pointer border-2 transition-all {!PRESET_COLORS.includes(
							color
						)
							? 'border-base-800 dark:border-base-0 scale-110'
							: 'border-transparent hover:scale-110'}"
						style="background-color: {color};"
						title={$i18n.t('Custom color')}
					>
						<input
							type="color"
							bind:value={color}
							aria-label={$i18n.t('Custom color')}
							class="opacity-0 w-0 h-0 absolute"
						/>
					</label>
				</div>
			</div>
		</div>

		<!-- Bottom toolbar -->
		<div class="flex items-center px-4 pb-3.5 pt-2 gap-2">
			{#if calendar && !calendar.is_default && !calendar.is_system}
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
					type="button"
					on:click={() => (showDeleteConfirm = true)}
					disabled={loading}
				>
					{$i18n.t('Delete')}
				</button>
			{/if}
			<button
				class="ml-auto flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
				type="button"
				on:click={() => (show = false)}
			>
				{$i18n.t('Cancel')}
			</button>
			<button
				class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
				on:click={submitHandler}
				type="button"
				disabled={loading}
			>
				{calendar ? $i18n.t('Save') : $i18n.t('Create')}
				{#if loading}
					<span class="shrink-0"><Spinner className="size-3" /></span>
				{/if}
			</button>
		</div>
	</div>
</Modal>

<ConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete Calendar')}
	message={$i18n.t(
		'This will permanently delete the calendar "{{name}}" and all its events. This action cannot be undone.',
		{ name: calendar?.name ?? '' }
	)}
	confirmLabel={$i18n.t('Delete')}
	onConfirm={() => {
		dispatch('delete', calendar?.id);
		show = false;
	}}
/>
