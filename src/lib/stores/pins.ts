import { derived, get, readonly, writable } from 'svelte/store';
import { toast } from 'svelte-sonner';
import { getPins, pinResource, unpinResource, type Pin, type PinType } from '$lib/apis/pins';
import { updateUserSettings } from '$lib/apis/users';
import { settings } from './index';
import { pinnedChats } from './chatList';

const pinsStore = writable<Pin[]>([]);
export const pins = readonly(pinsStore);
export const resetPinState = () => pinsStore.set([]);

export const refreshPins = async (token: string) => {
	pinsStore.set(await getPins(token).catch(() => []));
};

export const isPinned = (pins: Pin[], type: PinType, id: string) =>
	pins.some((pin) => pin.resource_type === type && pin.resource_id === id);

type PinnedChat = { id: string; [key: string]: any };
export type PinnedItem =
	| { type: 'chat'; id: string; chat: PinnedChat }
	| { type: PinType; id: string; title: string; icon: string | null };

// Before anything was reordered here, the order the pinned notes had.
const savedOrder = derived(
	settings,
	($settings) => $settings?.pinnedOrder ?? $settings?.pinnedNotesOrder ?? []
);

/** Pinned chats and everything else pinned, in the user's order. */
export const pinnedItems = derived(
	[pinnedChats, pins, savedOrder],
	([$pinnedChats, $pins, $savedOrder]): PinnedItem[] => {
		const position = new Map($savedOrder.map((id, index) => [id, index]));
		return [
			...$pinnedChats.map((chat) => ({ type: 'chat' as const, id: chat.id, chat })),
			...$pins.map(({ resource_type, resource_id, title, icon }) => ({
				type: resource_type,
				id: resource_id,
				title,
				icon
			}))
		].sort((a, b) => (position.get(a.id) ?? Infinity) - (position.get(b.id) ?? Infinity) || 0);
	}
);

/** Put a pinned item beside another one, or last. */
export const movePin = async (
	token: string,
	id: string,
	target: { id: string; position: 'before' | 'after' } | null = null
) => {
	const order = [
		...new Set([...get(savedOrder), ...get(pinnedItems).map((item) => item.id)])
	].filter((other) => other !== id);
	const index = target
		? order.indexOf(target.id) + (target.position === 'after' ? 1 : 0)
		: order.length;
	order.splice(index, 0, id);
	settings.set({ ...get(settings), pinnedOrder: order });
	await updateUserSettings(token, { ui: { pinnedOrder: order } }).catch((error) =>
		toast.error(`${error}`)
	);
};

export const togglePin = async (token: string, type: PinType, id: string) => {
	const pinned = isPinned(get(pins), type, id);
	try {
		await (pinned ? unpinResource : pinResource)(token, type, id);
	} catch (error) {
		toast.error(`${error}`);
		return;
	}
	if (!pinned) await movePin(token, id);
	await refreshPins(token);
};
