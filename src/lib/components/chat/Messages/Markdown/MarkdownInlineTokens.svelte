<script lang="ts">
	import DOMPurify from 'dompurify';
	import type { i18n as I18n } from 'i18next';

	import type { Token, Tokens } from 'marked';
	import type { Readable } from 'svelte/store';
	import { isMachinePath, linkMachinePaths } from '../machinePaths';
	import type { AppLayoutContext } from '$lib/types';
	import { getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { pageTabKey } from '$lib/components/chat/Tabs/tabs';

	const i18n = getContext<Readable<I18n>>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	const machineDocument = getContext<
		| {
				localPath: (ref: string) => string | null;
				resolveImage: (ref: string) => Promise<string | null>;
		  }
		| undefined
	>('machine-document');
	const markdown = getContext<
		| {
				allowRemoteContent: boolean;
				document?: boolean;
				parseInline?: (tokens: Token[]) => string;
		  }
		| undefined
	>('markdown');

	import { WEBUI_BASE_URL } from '$lib/constants';
	import { config, skills, machineSkills, user } from '$lib/stores';
	import { decodeString, safeLinkUrl, sanitizeDocument, unescapeHtml } from '$lib/utils';

	import Image from '$lib/components/common/Image.svelte';
	import KatexRenderer from './KatexRenderer.svelte';
	import HtmlToken from './HTMLToken.svelte';
	import TextToken from './MarkdownInlineTokens/TextToken.svelte';
	import CodespanToken from './MarkdownInlineTokens/CodespanToken.svelte';
	import MentionToken from './MarkdownInlineTokens/MentionToken.svelte';
	import NoteLinkToken from './MarkdownInlineTokens/NoteLinkToken.svelte';
	import SourceToken from './SourceToken.svelte';

	export let id: string;
	export let done = true;
	export let onOpenPath: ((path: string) => void) | null = null;
	export let tokens: Token[];
	export let sourceIds = [];
	export let onSourceClick: Function = () => {};
	$: displayTokens = onOpenPath ? tokens.flatMap(linkMachinePaths) : tokens;
	$: inlineProps = { sourceIds, onSourceClick, onOpenPath };
	$: canUseNotes =
		($config?.features?.enable_notes ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true));

	/**
	 * Check if a URL is a same-origin note link and return the note ID if so.
	 */
	const getNoteIdFromHref = (href: string): string | null => {
		try {
			const url = new URL(href, window.location.origin);
			if (url.origin === window.location.origin) {
				const match = url.pathname.match(/^\/notes\/([^/]+)$/);
				if (match) {
					return match[1];
				}
			}
		} catch {
			// Invalid URL
		}
		return null;
	};

	const getLinkToken = (token: Tokens.Link | Tokens.Generic) => ({
		isAutolink: !token.raw.startsWith('['),
		href: token.href,
		safeHref: safeLinkUrl(token.href),
		noteId: getNoteIdFromHref(token.href),
		text: token.text
	});

	/**
	 * Handle link clicks - intercept same-origin app URLs for in-app navigation
	 */
	const handleLinkClick = (e: MouseEvent, href: string) => {
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		try {
			const url = new URL(href, window.location.origin);
			const folderId = url.pathname.match(/^\/folders\/([^/]+)\/?$/)?.[1];
			// Check if same origin and an in-app route
			if (url.origin === window.location.origin && (folderId || pageTabKey(url))) {
				e.preventDefault();
				if (!folderId && appLayout?.openPageTab && !url.pathname.startsWith('/c/'))
					appLayout.openPageTab({ href: url.pathname + url.search + url.hash, label: '' });
				else goto(url.pathname + url.search + url.hash);
			} else if (onOpenPath) {
				const path = decodeString(href.split('#')[0]);
				if (isMachinePath(path)) {
					e.preventDefault();
					onOpenPath(path);
				}
			}
		} catch {
			// Invalid URL, let browser handle it
		}
	};
	$: inlineHtml =
		markdown?.document && tokens.some((token) => token.type === 'html')
			? sanitizeDocument(
					// The list item already renders its own task checkbox.
					markdown.parseInline?.(tokens.filter((token) => token.type !== 'checkbox')) ?? ''
				)
			: null;
</script>

<!-- Keep paired inline HTML tags together; sanitizing individual tags loses their contents. -->
{#if inlineHtml !== null}
	{@html inlineHtml}
{/if}{#each inlineHtml === null ? displayTokens : [] as token, tokenIdx (tokenIdx)}
	{#if token.type === 'machinePath'}
		<button
			type="button"
			class="max-w-full cursor-pointer text-start break-all hover:opacity-75"
			title={$i18n.t('Open')}
			on:click={() => onOpenPath?.(token.path)}>{token.path}</button
		>
	{:else if token.type === 'escape'}
		{token.text}
	{:else if token.type === 'html'}
		<HtmlToken {id} {token} {onSourceClick} />
	{:else if token.type === 'link'}
		{@const linkToken = getLinkToken(token)}
		{#if linkToken.noteId && canUseNotes && !markdown?.document && markdown?.allowRemoteContent !== false}
			<NoteLinkToken noteId={linkToken.noteId} href={linkToken.href} />
		{:else if token.tokens && !linkToken.isAutolink}
			<a
				href={linkToken.safeHref}
				target="_blank"
				rel="nofollow"
				title={token.title}
				on:click={(e) => handleLinkClick(e, linkToken.href)}
			>
				<svelte:self id={`${id}-a`} tokens={token.tokens} {sourceIds} {onSourceClick} {done} />
			</a>
		{:else}
			<a
				href={linkToken.safeHref}
				target="_blank"
				rel="nofollow"
				title={token.title}
				on:click={(e) => handleLinkClick(e, linkToken.href)}>{linkToken.text}</a
			>
		{/if}
	{:else if token.type === 'image'}
		{#if machineDocument?.localPath(token.href)}
			{#await machineDocument.resolveImage(token.href)}
				<span class="text-xs text-base-400">{token.text}</span>
			{:then url}
				{#if url}<img src={url} alt={token.text} data-machine-resolved="true" />{:else}<span
						class="text-xs text-base-400">Image unavailable: {token.text}</span
					>{/if}
			{/await}
		{:else}<Image src={token.href} alt={token.text} allowExternal={true} />{/if}
	{:else if token.type === 'strong'}
		<strong><svelte:self id={`${id}-strong`} tokens={token.tokens} {...inlineProps} /></strong>
	{:else if token.type === 'em'}
		<em><svelte:self id={`${id}-em`} tokens={token.tokens} {...inlineProps} /></em>
	{:else if token.type === 'codespan'}
		<CodespanToken
			{token}
			{done}
			onOpenPath={onOpenPath && isMachinePath(token.text) ? onOpenPath : null}
		/>
	{:else if token.type === 'br'}
		<br />
	{:else if token.type === 'del'}
		<del><svelte:self id={`${id}-del`} tokens={token.tokens} {...inlineProps} /></del>
	{:else if token.type === 'underline'}
		<u><svelte:self id={`${id}-underline`} tokens={token.tokens} {...inlineProps} /></u>
	{:else if token.type === 'inlineKatex'}
		{#if token.text}
			<KatexRenderer content={token.text} displayMode={token?.displayMode ?? false} />
		{/if}
	{:else if token.type === 'iframe'}
		<iframe
			src="{WEBUI_BASE_URL}/api/v1/files/{token.fileId}/content"
			title={token.fileId}
			width="100%"
			frameborder="0"
			on:load={(e) => {
				try {
					e.currentTarget.style.height =
						e.currentTarget.contentWindow.document.body.scrollHeight + 20 + 'px';
				} catch {}
			}}
		></iframe>
	{:else if token.type === 'mention'}
		{#if token.triggerChar === '$' && ![...($skills ?? []), ...($machineSkills ?? [])].some((skill) => skill.id === token.id && skill.is_active)}
			{token.raw}
		{:else}
			<MentionToken {token} />
		{/if}
	{:else if token.type === 'ruby'}
		<ruby
			>{#each token.pairs as pair}{unescapeHtml(pair.base)}<rt>{unescapeHtml(pair.rt)}</rt
				>{/each}</ruby
		>
	{:else if token.type === 'footnote'}
		{@html DOMPurify.sanitize(
			`<sup class="footnote-ref footnote-ref-text">${token.escapedText}</sup>`
		) || ''}
	{:else if token.type === 'citation'}
		{#if (sourceIds ?? []).length > 0}
			<SourceToken {token} onClick={onSourceClick} />
		{:else}
			<TextToken {token} {done} />
		{/if}
	{:else if token.type === 'text'}
		{#if markdown?.document}
			{unescapeHtml(token.text)}
		{:else}
			<TextToken {token} {done} />
		{/if}
	{/if}
{/each}
