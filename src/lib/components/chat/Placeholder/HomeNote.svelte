<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import type { AppLayoutContext } from '$lib/types';
	import type { Editor } from '@tiptap/core';
	import { getContext, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { goto } from '$app/navigation';
	import { socket, user } from '$lib/stores';
	import { getNoteById } from '$lib/apis/notes';
	import RichTextInput from '$lib/components/common/RichTextInput.svelte';
	import { getNoteContentExtensions } from '$lib/components/notes/extensions';
	import { createNoteDirectory, noteHref } from '$lib/components/notes/links';
	import { noteMarkdownToHtml } from '$lib/components/notes/markdown';
	import HomeTile from './HomeTile.svelte';

	export let id: string;

	const i18n: typeof i18nType = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	let note: any = null;
	let unavailable = false;
	$: page = note?.data?.pages?.[0];

	const load = async () => {
		if (writing) return;
		try {
			note = await getNoteById(getAccessToken(), id);
			directory.set(note);
			unavailable = false;
		} catch {
			unavailable = true;
		}
	};
	onMount(load);

	const directory = createNoteDirectory();
	const extensions = getNoteContentExtensions({
		directory,
		currentNoteId: () => id,
		i18n,
		onOpen: (target) => {
			const href = noteHref(target);
			if (appLayout?.openPageTab)
				appLayout.openPageTab({ href, label: directory.title(target, id) || '' });
			else goto(href);
		}
	});

	// Only someone writing joins the note. Others would see everyone with it on their Home as being in it.
	let writing = false;
	/** The shared text has arrived, so it can take the place of what was shown. */
	let ready = false;
	let tile: HTMLElement;
	let input: RichTextInput;
	let editor: Editor;
	let clicked: { x: number; y: number };

	const write = (event: MouseEvent) => {
		if (writing || !note?.write_access || (event.target as Element).closest('a')) return;
		clicked = { x: event.clientX, y: event.clientY };
		ready = false;
		writing = true;
	};

	/** Does what the click that started the writing was for: ticks the box, or puts the cursor there. */
	const start = () => {
		if (ready || !editor?.isEditable) return;
		ready = true;
		requestAnimationFrame(() => {
			const target = document.elementFromPoint(clicked.x, clicked.y);
			const position = editor.view.posAtCoords({ left: clicked.x, top: clicked.y });
			editor.commands.focus(position?.pos ?? 'end', { scrollIntoView: false });
			if (target instanceof HTMLInputElement && target.type === 'checkbox') target.click();
		});
	};

	const leave = async (event: FocusEvent) => {
		// Going to another window is not leaving.
		if (!writing || !document.hasFocus() || tile.contains(event.relatedTarget as Node | null))
			return;
		try {
			await input.flush();
			// Back already while it was saving.
			if (!tile.contains(document.activeElement)) writing = false;
		} catch (error) {
			// Not saved, so what was written stays.
			toast.error(`${error}`);
		}
	};
</script>

<svelte:document on:visibilitychange={() => !document.hidden && load()} />

<HomeTile title={note?.title ?? ''} href="/notes/{id}">
	{#if unavailable}
		<p class="text-base-400">{$i18n.t('Unavailable')}</p>
	{:else if page}
		<!-- The keyboard gets in through the note's own page. -->
		<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
		<div
			bind:this={tile}
			class="relative h-full overflow-y-auto scrollbar-none {note.write_access
				? 'cursor-text'
				: ''}"
			on:click={write}
			on:focusout={leave}
		>
			{#if !writing || !ready}
				{#key page.content}
					<RichTextInput
						id="home-note-{id}"
						className="input-prose-sm text-[0.8125rem]!"
						json
						value={page.content?.json}
						html={page.content?.html || noteMarkdownToHtml(page.content?.md ?? '')}
						fileIds={page.content?.file_ids}
						{extensions}
						link
						image
						attachments
						editable={false}
						showFormattingToolbar={false}
						placeholder={$i18n.t('Write something...')}
					/>
				{/key}
			{/if}
			{#if writing}
				<div class={ready ? 'h-full' : 'invisible absolute inset-x-0 top-0'}>
					<RichTextInput
						bind:this={input}
						id="home-note-{id}-editor"
						className="input-prose-sm min-h-full text-[0.8125rem]!"
						json
						value={page.content?.json}
						html={page.content?.html || noteMarkdownToHtml(page.content?.md ?? '')}
						fileIds={page.content?.file_ids}
						{extensions}
						link
						image
						attachments
						collaboration
						documentId="note:{id}:page:{page.id}:{page.generation}"
						socket={$socket}
						user={$user}
						showFormattingToolbar={false}
						placeholder={$i18n.t('Write something...')}
						on:editor={(event) => {
							editor = event.detail;
							// An empty note has nothing to wait for.
							if (!page.content?.md?.trim()) start();
						}}
						onChange={(content) => {
							if (!ready && content.md.trim()) start();
							if (ready) page.content = content;
						}}
					/>
				</div>
			{/if}
		</div>
	{/if}
</HomeTile>
