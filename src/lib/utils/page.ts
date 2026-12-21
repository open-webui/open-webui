import { getContext, onDestroy, type Snippet } from 'svelte';
import { derived, readable, type Readable, type Writable } from 'svelte/store';
import { page } from '$app/stores';
import { goto } from '$app/navigation';

export type PageContext = {
	url: Writable<URL>;
	active: Readable<boolean>;
	goto: typeof goto;
	setTitle: (title: string) => void;
	/** A page's own buttons on its tab, as a chat's menu sits on its tab. */
	setActions: (actions: Snippet | undefined) => void;
	/** Replaces the tab's title while the page is being renamed there. */
	setTitleEditor: (editor: Snippet | undefined) => void;
	/** What double-clicking the tab's title does. */
	setRename: (rename: (() => void) | undefined) => void;
	beforeLeave: Set<() => boolean | void | Promise<boolean | void>>;
	/** Saves pending edits without asking, so a chat beside the page reads what is on screen. */
	beforeAttach: Set<() => void | Promise<void>>;
};

export function getPageContext() {
	const tab = getContext<PageContext | undefined>('page');
	return {
		tab,
		active: tab?.active ?? readable(true),
		url: tab?.url ?? derived(page, ($page) => $page.url),
		goto: tab?.goto ?? goto
	};
}

export function onTabAttach(callback: () => void | Promise<void>) {
	const { tab } = getPageContext();
	tab?.beforeAttach.add(callback);
	onDestroy(() => tab?.beforeAttach.delete(callback));
}

export function onTabLeave(callback: () => boolean | void | Promise<boolean | void>) {
	const { tab } = getPageContext();
	tab?.beforeLeave.add(callback);
	onDestroy(() => tab?.beforeLeave.delete(callback));
}
