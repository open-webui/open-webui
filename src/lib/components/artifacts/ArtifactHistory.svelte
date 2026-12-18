<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import VersionMenuItem from '$lib/components/workspace/common/VersionMenuItem.svelte';
	import {
		deleteArtifactHistoryVersion,
		getArtifactHistory,
		getArtifactHistoryEntry,
		setArtifactVersion,
		type Artifact,
		type ArtifactHistoryEntry
	} from '$lib/apis/artifacts';

	export let artifact: Artifact;
	/** The earlier version being looked at; null is the current one. */
	export let selected: ArtifactHistoryEntry | null = null;
	export let onChange: (artifact: Artifact) => void;
	export let onClose: () => void;

	const i18n: typeof i18nType = getContext('i18n');

	let show = false;
	let page = 1;
	let history: ArtifactHistoryEntry[] = [];
	let current: ArtifactHistoryEntry | null = null;
	let loading = false;
	let failed = false;
	let restoring = false;
	let showDeleteVersion = false;
	let deleteVersionId = '';

	const loadHistory = async () => {
		loading = true;
		failed = false;
		try {
			history = await getArtifactHistory(getAccessToken(), artifact.id, page);
			current =
				history.find((entry) => entry.id === artifact.version_id) ??
				(await getArtifactHistoryEntry(getAccessToken(), artifact.id, artifact.version_id));
		} catch (e) {
			failed = true;
			toast.error(`${e}`);
		} finally {
			loading = false;
		}
	};

	const deleteVersion = async () => {
		try {
			await deleteArtifactHistoryVersion(getAccessToken(), artifact.id, deleteVersionId);
			if (selected?.id === deleteVersionId) selected = null;
			page = 1;
			await loadHistory();
			toast.success($i18n.t('Version deleted'));
		} catch (e) {
			toast.error(`${e}`);
		}
	};

	const restore = async () => {
		if (!selected || restoring) return;
		restoring = true;
		try {
			onChange(
				await setArtifactVersion(getAccessToken(), artifact.id, selected.id, artifact.version_id)
			);
			selected = null;
		} catch (e) {
			toast.error(`${e}`);
		} finally {
			restoring = false;
		}
	};
</script>

<ConfirmDialog
	bind:show={showDeleteVersion}
	title={$i18n.t('Delete Version')}
	message={$i18n.t(
		"Are you sure you want to delete this version? Child versions will be relinked to this version's parent."
	)}
	confirmLabel={$i18n.t('Delete')}
	onConfirm={deleteVersion}
/>

<div class="flex h-8 shrink-0 items-center gap-2 px-2.5 text-xs text-base-500">
	<Dropdown bind:show align="start">
		<button
			type="button"
			class="flex min-w-0 items-center gap-1.5 transition hover:text-base-900 dark:hover:text-base-100"
			disabled={restoring}
			on:click={() => {
				page = 1;
				loadHistory();
			}}
		>
			<span class="truncate">
				{selected ? selected.commit_message || selected.id.slice(0, 7) : $i18n.t('Current version')}
			</span>
			<span class="sr-only">{$i18n.t('Select version')}</span>
			<ChevronDown className="size-3 shrink-0" />
		</button>
		<div slot="content">
			<DropdownMenu className="w-72 max-w-[calc(100vw-2rem)]">
				<VersionMenuItem
					entry={current}
					status={$i18n.t('Current')}
					selected={!selected}
					onSelect={() => {
						selected = null;
						show = false;
					}}
				/>
				{#if loading}
					<div class="flex justify-center py-2"><Spinner className="size-4" /></div>
				{:else if failed}
					<button type="button" on:click={loadHistory}>{$i18n.t('Retry')}</button>
				{:else}
					{#if history.some((entry) => entry.id !== artifact.version_id)}
						<hr class="my-1 border-base-100 dark:border-base-850" />
					{/if}
					{#each history.filter((entry) => entry.id !== artifact.version_id) as entry (entry.id)}
						<VersionMenuItem
							{entry}
							selected={entry.id === selected?.id}
							onSelect={() => {
								selected = entry;
								show = false;
							}}
							onDelete={artifact.write_access
								? () => {
										deleteVersionId = entry.id;
										show = false;
										showDeleteVersion = true;
									}
								: undefined}
						/>
					{/each}
					{#if page > 1 || history.length === 20}
						<div class="flex justify-between gap-2 pt-1">
							<button
								type="button"
								disabled={page === 1}
								on:click={() => {
									page--;
									loadHistory();
								}}>{$i18n.t('Previous')}</button
							>
							<button
								type="button"
								disabled={history.length < 20}
								on:click={() => {
									page++;
									loadHistory();
								}}>{$i18n.t('Next')}</button
							>
						</div>
					{/if}
				{/if}
			</DropdownMenu>
		</div>
	</Dropdown>

	<span class="flex-1"></span>

	{#if selected && artifact.write_access}
		<button
			type="button"
			class="shrink-0 transition hover:text-base-900 disabled:opacity-50 dark:hover:text-base-100"
			disabled={restoring}
			on:click={restore}>{$i18n.t('Restore')}</button
		>
	{/if}
	<button
		type="button"
		class="flex size-5 shrink-0 items-center justify-center transition hover:text-base-900 dark:hover:text-base-100"
		aria-label={$i18n.t('Close')}
		on:click={() => {
			selected = null;
			onClose();
		}}
	>
		<XMark className="size-3.5" strokeWidth="2" />
	</button>
</div>
