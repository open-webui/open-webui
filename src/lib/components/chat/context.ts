import { getContext, setContext } from 'svelte';
import { writable, type Writable } from 'svelte/store';
import { chatId, models, temporaryChat, audioQueue, selectedMachineId } from '$lib/stores';
import type { ChatContext } from '$lib/types';

export const setChatContext = (context: ChatContext) => setContext('chat', context);

/** The enclosing chat's state, or the main chat's stores outside any chat. */
export const getChatContext = (): ChatContext =>
	getContext<ChatContext | undefined>('chat') ?? {
		chatId,
		models,
		temporary: temporaryChat,
		audioQueue,
		selectedMachineId
	};

// Keep history plain and cloneable. Replacing a message also replaces its store.
const messageStores = new WeakMap<object, Writable<any>>();

export const getMessageStore = (message: object | undefined) => {
	if (!message) return;
	let store = messageStores.get(message);
	if (!store) {
		store = writable(message);
		messageStores.set(message, store);
	}
	return store;
};
