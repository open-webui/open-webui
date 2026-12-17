<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import UserSettingRow from './UserSettingRow.svelte';
	import UserSettingSection from './UserSettingSection.svelte';
	import { getContext, onMount, tick } from 'svelte';
	import type { Writable } from 'svelte/store';
	import { updateUserSettings } from '$lib/apis/users';
	import {
		DEFAULT_KEYBINDINGS,
		eventToChord,
		formatChord,
		isConfigurableShortcut,
		keybindings,
		resetKeybindings,
		Shortcut,
		shortcuts
	} from '$lib/shortcuts';
	import type { KeybindingsMap, ShortcutDefinition } from '$lib/shortcuts';
	import { canUseCanvas, canUseNotes, settings, user } from '$lib/stores';
	import { canManageChats, canUseTemporaryChats } from '$lib/utils/settings-access';
	import Switch from '$lib/components/common/Switch.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import ShortcutItem from '../ShortcutItem.svelte';
	import KeyPill from '$lib/components/common/KeyPill.svelte';

	type ShortcutEntry = {
		id: Shortcut;
		shortcut: ShortcutDefinition;
	};
	type CategorizedShortcuts = {
		[category: string]: ShortcutEntry[];
	};
	type I18nStore = Writable<{
		t: (key: string, options?: Record<string, unknown>) => string;
	}>;

	const i18n: I18nStore = getContext('i18n');

	export let saveSettings: (updated: Record<string, unknown>) => Promise<void>;

	let categorizedShortcuts: CategorizedShortcuts = {};
	let isMac = false;
	let recordingShortcut: Shortcut | null = null;
	let enableKeyboardShortcuts = true;

	onMount(() => {
		isMac = /Mac/i.test(navigator.userAgent);
		enableKeyboardShortcuts = $settings?.keyboardShortcuts ?? true;
	});

	$: {
		const allShortcuts = Object.entries(shortcuts).filter(([id, shortcut]) => {
			if (id === Shortcut.NEW_NOTE && !$canUseNotes) return false;
			if (id === Shortcut.NEW_CANVAS && !$canUseCanvas) return false;
			if (
				id === Shortcut.NEW_TEMPORARY_CHAT &&
				!canUseTemporaryChats({ user: $user, config: null })
			) {
				return false;
			}
			if (id === Shortcut.DELETE_CHAT && !canManageChats({ user: $user, config: null }, 'delete')) {
				return false;
			}
			if (!shortcut.setting) {
				return true;
			}
			return ($settings as Record<string, unknown>)[shortcut.setting.id] === shortcut.setting.value;
		}) as [Shortcut, ShortcutDefinition][];

		categorizedShortcuts = allShortcuts.reduce<CategorizedShortcuts>((acc, [id, shortcut]) => {
			const category = shortcut.category;
			if (!acc[category]) {
				acc[category] = [];
			}
			acc[category].push({ id, shortcut });
			return acc;
		}, {});
	}

	const saveKeybindings = async (next: KeybindingsMap) => {
		keybindings.set(next);
		await updateUserSettings(getAccessToken(), { keybindings: next });
	};

	const setBinding = async (id: Shortcut, chord: string) => {
		if (!isConfigurableShortcut(id)) return;
		await saveKeybindings({ ...$keybindings, [id]: chord });
	};

	const resetBindings = async () => {
		resetKeybindings();
		await updateUserSettings(getAccessToken(), { keybindings: DEFAULT_KEYBINDINGS });
	};

	const getConflict = (id: Shortcut, chord: string): Shortcut | null => {
		// Modals always close on Esc on their own, so sharing it is not a conflict
		if (!isConfigurableShortcut(id) || !chord || chord === 'Escape') return null;
		for (const [otherId, otherChord] of Object.entries($keybindings)) {
			if (otherId !== id && formatChord(otherChord) === formatChord(chord))
				return otherId as Shortcut;
		}
		return null;
	};

	const focusBinding = async (id: Shortcut) => {
		await tick();
		document.getElementById(`shortcut-binding-${id}`)?.focus();
	};

	const startRecording = (id: Shortcut) => {
		recordingShortcut = id;
		focusBinding(id);
	};

	const handleRecordingKeydown = async (event: KeyboardEvent) => {
		if (!recordingShortcut) return;
		event.preventDefault();
		event.stopPropagation();

		const id = recordingShortcut;
		if (event.key === 'Escape' || event.key === 'Tab') {
			recordingShortcut = null;
			focusBinding(id);
			return;
		}

		const chord = eventToChord(event);
		if (!chord) return;

		await setBinding(id, chord);
		recordingShortcut = null;
		focusBinding(id);
	};
</script>

<svelte:window on:keydown|capture={handleRecordingKeydown} />

<div id="tab-shortcuts" class="flex h-full flex-col text-sm">
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		<UserSettingSection title={$i18n.t('Shortcuts')} first>
			<UserSettingRow
				let:labelId
				description={$i18n.t('settings.personal.shortcuts.enableKeyboardShortcuts.description')}
			>
				<span slot="label">
					{$i18n.t('settings.personal.shortcuts.enableKeyboardShortcuts.label')}
				</span>

				<div class="flex shrink-0 items-center justify-end gap-1.5">
					<Switch
						ariaLabelledbyId={labelId}
						tooltip={true}
						bind:state={enableKeyboardShortcuts}
						on:change={() => {
							saveSettings({ keyboardShortcuts: enableKeyboardShortcuts });
						}}
					/>
				</div>
			</UserSettingRow>
		</UserSettingSection>

		<!-- $i18n.t('settings.personal.shortcuts.command.label') -->
		{#each Object.entries(categorizedShortcuts) as [category, items], categoryIndex}
			<UserSettingSection title={$i18n.t(category)}>
				<div role="list" aria-label={$i18n.t(category)} class="flex flex-col gap-2">
					<!-- {$i18n.t('Chat')} -->
					<!-- {$i18n.t('Global')} -->
					<!-- {$i18n.t('Input')} -->
					<!-- {$i18n.t('Message')} -->

					<!-- {$i18n.t('New Chat')} -->
					<!-- {$i18n.t('New Temporary Chat')} -->
					<!-- {$i18n.t('Delete Chat')} -->
					<!-- {$i18n.t('Open Model Selector')} -->
					<!-- {$i18n.t('Toggle Dictation')} -->
					<!-- {$i18n.t('Navigate to Previous Chat')} -->
					<!-- {$i18n.t('Navigate to Next Chat')} -->
					<!-- {$i18n.t('Search')} -->
					<!-- {$i18n.t('Open Settings')} -->
					<!-- {$i18n.t('Show Shortcuts')} -->
					<!-- {$i18n.t('Toggle Sidebar')} -->
					<!-- {$i18n.t('Toggle Controls')} -->
					<!-- {$i18n.t('Close Modal')} -->
					<!-- {$i18n.t('Focus Chat Input')} -->
					<!-- {$i18n.t('Accept Autocomplete Generation\nJump to Prompt Variable')} -->
					<!-- {$i18n.t('Prevent File Creation')} -->
					<!-- {$i18n.t('Attach File From Knowledge')} -->
					<!-- {$i18n.t('Add Custom Prompt')} -->
					<!-- {$i18n.t('Talk to Model')} -->
					<!-- {$i18n.t('Generate Message Pair')} -->
					<!-- {$i18n.t('Regenerate Response')} -->
					<!-- {$i18n.t('Allow Tool Call')} -->
					<!-- {$i18n.t('Deny Tool Call')} -->
					<!-- {$i18n.t('Stop Generating')} -->
					<!-- {$i18n.t('Edit Last Message')} -->
					<!-- {$i18n.t('Copy Last Response')} -->
					<!-- {$i18n.t('Copy Last Code Block')} -->

					<!-- {$i18n.t('Only active when "Paste Large Text as File" setting is toggled on.')} -->
					<!-- {$i18n.t('Only active when the chat input is in focus.')} -->
					<!-- {$i18n.t('Only active when a tool call is waiting for approval.')} -->
					<!-- {$i18n.t('Only active when the chat input is in focus and an LLM is generating a response.')} -->
					<!-- {$i18n.t('Only can be triggered when the chat input is in focus.')} -->

					<!-- {$i18n.t('Voice')} -->
					<!-- {$i18n.t('Toggle Mute')} -->
					<!-- {$i18n.t('Only active during Voice Mode.')} -->
					<!-- {$i18n.t('Reset Defaults')} -->
					<!-- {$i18n.t('Press keys...')} -->
					<!-- {$i18n.t('Unassigned')} -->
					<!-- {$i18n.t('Also bound to {{action}}')} -->
					{#each items as { id, shortcut }}
						{@const configurable = isConfigurableShortcut(id)}
						{@const chord = configurable ? $keybindings[id] : ''}
						{@const conflict = configurable ? getConflict(id, chord) : null}
						<div role="listitem" class="flex flex-col gap-2">
							<div class="flex min-h-7 w-full items-center justify-between gap-3">
								<ShortcutItem {id} {shortcut} {isMac} compact />

								<div class="flex w-[9.5rem] shrink-0 items-center justify-end gap-1">
									{#if configurable}
										{#if recordingShortcut === id}
											<span
												id="shortcut-binding-{id}"
												tabindex="-1"
												class="inline-flex min-h-[1.125rem] items-center rounded-full bg-base-100 px-[0.4375rem] py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
											>
												{$i18n.t('Press keys...')}
											</span>
										{:else if chord}
											<button
												id="shortcut-binding-{id}"
												class="inline-flex rounded-full"
												title={$i18n.t('Click to rebind')}
												on:click={() => startRecording(id)}
											>
												<KeyPill text={formatChord(chord)} />
											</button>
											<button
												class="rounded-lg p-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
												type="button"
												aria-label={$i18n.t('Remove')}
												title={$i18n.t('Remove')}
												on:click={async () => {
													await setBinding(id, '');
													focusBinding(id);
												}}
											>
												<XMark className="size-3" strokeWidth="2" />
											</button>
										{:else}
											<button
												id="shortcut-binding-{id}"
												class="text-[0.625rem] text-base-500 transition hover:text-base-400 dark:text-base-600"
												on:click={() => startRecording(id)}
											>
												{$i18n.t('Unassigned')}
											</button>
										{/if}

										{#if conflict}
											<span
												class="text-[0.5625rem] text-amber-500"
												title={$i18n.t('Also bound to {{action}}', {
													action: shortcuts[conflict]?.name($i18n.t) ?? conflict
												})}>!</span
											>
										{/if}
									{:else}
										<ShortcutItem {id} {shortcut} {isMac} keysOnly />
									{/if}
								</div>
							</div>
							{#if shortcut.description || shortcut.tooltip}
								<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
									{[
										shortcut.description?.($i18n.t),
										shortcut.tooltip ? $i18n.t(shortcut.tooltip) : ''
									]
										.filter(Boolean)
										.join(' ')}
								</p>
							{/if}
						</div>
					{/each}
				</div>
			</UserSettingSection>
		{/each}
	</div>

	<div class="shrink-0 flex justify-end pt-3 text-sm font-normal">
		<button
			class="text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-0"
			on:click={resetBindings}
		>
			{$i18n.t('settings.personal.shortcuts.resetDefaults.label')}
		</button>
	</div>
</div>
