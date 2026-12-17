import { getAccessToken } from '$lib/stores/session';
import { get, readable } from 'svelte/store';
import { socket } from '$lib/stores';
import { getChatChildren, type ChatChild } from '$lib/apis/chats';

/** A chat's subagents, background commands and timers, kept current while anything reads them. */
export const createChatThreads = (chatId: string) => {
	let reload = async () => {};
	const { subscribe } = readable<ChatChild[]>([], (set) => {
		let threads: ChatChild[] = [];
		reload = async () => {
			const result = await getChatChildren(getAccessToken(), chatId).catch(() => null);
			if (result) set((threads = result));
		};

		const onEvent = (event: any) => {
			if (
				event.chat_id === chatId &&
				['chat:children', 'chat:active', 'chat:reload'].includes(event.data?.type)
			)
				reload();
		};

		// Subagents and commands report only that they started.
		const interval = setInterval(() => {
			if (
				!document.hidden &&
				threads.some(({ status }) => status === 'waiting' || status === 'running')
			)
				reload();
		}, 3000);

		const io = get(socket);
		io?.on('events', onEvent);
		reload();
		return () => {
			clearInterval(interval);
			io?.off('events', onEvent);
			reload = async () => {};
		};
	});
	return { subscribe, reload: () => reload() };
};
