<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import dayjs from '$lib/dayjs';
	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import RichTextInput from '$lib/components/common/RichTextInput.svelte';
	import { noteMarkdownToHtml } from './markdown';
	import { getNoteHistory, getNoteHistoryById, restoreNoteHistoryById } from '$lib/apis/notes';
	import type { NoteContent } from '$lib/apis/notes';

	const i18n: any = getContext('i18n');

	export let show = false;
	export let noteId: string;
	export let pageId: string;
	export let pageTitle = '';
	export let editable = false;
	/** The note editor's extensions, so links, embeds, callouts and attachments render as on the page. */
	export let extensions: import('@tiptap/core').AnyExtension[] = [];
	/** Called before restoring, so unsaved edits are kept in history first. */
	export let beforeRestore: () => Promise<void> = async () => {};

	let entries: { id: string; title: string; created_at: number }[] | null = null;
	let selected: { id: string; snapshot: NoteContent } | null = null;
	let restoring = false;

	$: if (show) load(noteId, pageId);
	async function load(noteId: string, pageId: string) {
		entries = null;
		selected = null;
		entries = await getNoteHistory(getAccessToken(), noteId, pageId).catch(() => []);
		if (entries.length) select(entries[0].id);
	}
	async function select(historyId: string) {
		selected = await getNoteHistoryById(getAccessToken(), noteId, historyId).catch(() => null);
	}
	async function restore() {
		if (!selected) return;
		restoring = true;
		try {
			await beforeRestore();
			await restoreNoteHistoryById(getAccessToken(), noteId, selected.id);
			toast.success($i18n.t('Restored'));
			show = false;
		} catch (error) {
			toast.error(String(error));
		} finally {
			restoring = false;
		}
	}
</script>

<Modal bind:show size="lg" ariaLabel={$i18n.t('Version history')}>
	<div class="flex h-[min(36rem,80dvh)] flex-col p-1">
		<div class="flex items-center justify-between px-3 pt-2 pb-3">
			<div class="min-w-0">
				<div class="text-sm">{$i18n.t('Version history')}</div>
				<div class="truncate text-xs text-base-500">{pageTitle}</div>
			</div>
			{#if editable && selected}
				<button
					class="rounded-full bg-base-900 px-3 py-1 text-xs text-base-0 transition hover:bg-base-800 disabled:opacity-50 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-200"
					disabled={restoring}
					on:click={restore}>{$i18n.t('Restore')}</button
				>
			{/if}
		</div>
		{#if entries === null}
			<div class="flex flex-1 items-center justify-center"><Spinner className="size-4" /></div>
		{:else if !entries.length}
			<p class="px-3 text-xs text-base-500">
				{$i18n.t('Versions are kept when everyone stops editing a page and before it is replaced.')}
			</p>
		{:else}
			<div class="flex min-h-0 flex-1 gap-3">
				<ul class="w-48 shrink-0 overflow-y-auto" aria-label={$i18n.t('Versions')}>
					{#each entries as entry}
						<li>
							<button
								aria-current={selected?.id === entry.id ? 'true' : undefined}
								class="w-full rounded-lg px-3 py-1.5 text-start text-xs transition {selected?.id ===
								entry.id
									? 'bg-base-1000/[0.05] text-base-900 dark:bg-base-0/[0.06] dark:text-base-100'
									: 'text-base-600 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'}"
								on:click={() => select(entry.id)}
							>
								{dayjs(entry.created_at / 1000000)
									.locale($i18n.language)
									.format('lll')}
							</button>
						</li>
					{/each}
				</ul>
				<div class="min-w-0 flex-1 overflow-y-auto pe-3 text-sm">
					{#if selected}
						<!-- The page's own editor, read-only, so a snapshot looks exactly like the page did. -->
						{#key selected.id}
							<RichTextInput
								className="input-prose-sm min-h-[12rem]"
								json={true}
								value={selected.snapshot.json ?? null}
								html={selected.snapshot.html || noteMarkdownToHtml(selected.snapshot.md ?? '')}
								fileIds={selected.snapshot.file_ids}
								editable={false}
								link={true}
								image={true}
								attachments={true}
								showFormattingToolbar={false}
								{extensions}
							/>
						{/key}
					{/if}
				</div>
			</div>
		{/if}
	</div>
</Modal>
