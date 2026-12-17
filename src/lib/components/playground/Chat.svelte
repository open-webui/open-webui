<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import { v4 as uuidv4 } from 'uuid';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import { toast } from 'svelte-sonner';

	import { onMount, tick, getContext } from 'svelte';

	import {
		OLLAMA_API_BASE_URL,
		OPENAI_API_BASE_URL,
		WEBUI_API_BASE_URL,
		WEBUI_BASE_URL
	} from '$lib/constants';
	import { baseModels, WEBUI_NAME, config, user, models, settings } from '$lib/stores';

	import { chatCompletion } from '$lib/apis/openai';

	import { splitStream, resolveDefaultModelIds } from '$lib/utils';
	import Collapsible from '../common/Collapsible.svelte';
	import Dropdown from '../common/Dropdown.svelte';
	import DropdownMenu from '../common/DropdownMenu.svelte';
	import DropdownSub from '../common/DropdownSub.svelte';

	import Messages from '$lib/components/playground/Chat/Messages.svelte';
	import AdvancedParams from '$lib/components/chat/Settings/Advanced/AdvancedParams.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import Pencil from '../icons/Pencil.svelte';
	import Cog6 from '../icons/Cog6.svelte';
	import AdjustmentsHorizontal from '../icons/AdjustmentsHorizontal.svelte';
	import Modal from '../common/Modal.svelte';
	import XMark from '../icons/XMark.svelte';
	import Sidebar from '../common/Sidebar.svelte';
	import ArrowRight from '../icons/ArrowRight.svelte';
	import Download from '../icons/Download.svelte';
	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';

	const i18n: any = getContext('i18n');

	let loaded = false;

	let selectedModelId = '';
	let loading = false;
	let stopResponseFlag = false;

	let systemTextareaElement: HTMLTextAreaElement;
	let messagesContainerElement: HTMLDivElement;

	let showSystem = false;
	let showSettings = false;
	let showControls = false;

	let params: Record<string, any> = {};

	let system = '';

	let role = 'user';
	let message = '';

	let messages = [];

	const scrollToBottom = () => {
		const element = messagesContainerElement;

		if (element) {
			element.scrollTop = element?.scrollHeight;
		}
	};

	const stopResponse = () => {
		stopResponseFlag = true;
		console.log('stopResponse');
	};

	const resizeSystemTextarea = async () => {
		await tick();
		if (systemTextareaElement) {
			systemTextareaElement.style.height = '';
			systemTextareaElement.style.height = Math.min(systemTextareaElement.scrollHeight, 555) + 'px';
		}
	};

	$: if (showSystem) {
		resizeSystemTextarea();
	}

	const chatCompletionHandler = async () => {
		if (selectedModelId === '') {
			toast.error($i18n.t('Please select a model.'));
			return;
		}

		const model = $baseModels.find((model) => model.id === selectedModelId);
		if (!model) {
			selectedModelId = '';
			return;
		}

		// Build params object, filtering out null/undefined values
		const activeParams = Object.fromEntries(
			Object.entries(params).filter(([_, v]) => v !== null && v !== undefined)
		);

		const [res, controller] = await chatCompletion(
			getAccessToken(),
			{
				model: model.id,
				stream: true,
				messages: [
					system
						? {
								role: 'system',
								content: system
							}
						: undefined,
					...messages
				].filter((message) => message),
				...(Object.keys(activeParams).length > 0 ? { params: activeParams } : {})
			},
			`${WEBUI_BASE_URL}/api`
		);

		let responseMessage;
		if (messages.at(-1)?.role === 'assistant') {
			responseMessage = messages.at(-1);
		} else {
			responseMessage = {
				role: 'assistant',
				content: ''
			};
			messages.push(responseMessage);
			messages = messages;
		}

		await tick();
		const textareaElement = document.getElementById(`assistant-${messages.length - 1}-textarea`);

		if (res && res.ok) {
			const reader = res.body
				.pipeThrough(new TextDecoderStream())
				.pipeThrough(splitStream('\n'))
				.getReader();

			while (true) {
				const { value, done } = await reader.read();
				if (done || stopResponseFlag) {
					if (stopResponseFlag) {
						controller.abort('User: Stop Response');
					}
					break;
				}

				try {
					let lines = value.split('\n');

					for (const line of lines) {
						if (line !== '') {
							console.log(line);
							if (line === 'data: [DONE]') {
								// responseMessage.done = true;
								messages = messages;
							} else {
								let data = JSON.parse(line.replace(/^data: /, ''));
								console.log(data);

								if (responseMessage.content == '' && data.choices[0].delta.content == '\n') {
									continue;
								} else {
									textareaElement.style.height = textareaElement.scrollHeight + 'px';

									responseMessage.content += data.choices[0].delta.content ?? '';
									messages = messages;

									textareaElement.style.height = textareaElement.scrollHeight + 'px';

									await tick();
								}
							}
						}
					}
				} catch (error) {
					console.log(error);
				}

				scrollToBottom();
			}
		}
	};

	const addHandler = async () => {
		if (message) {
			messages.push({
				role: role,
				content: message
			});
			messages = messages;
			message = '';
			await tick();
			scrollToBottom();
		}
	};

	const submitHandler = async () => {
		if (selectedModelId) {
			await addHandler();

			loading = true;
			await chatCompletionHandler();

			loading = false;
			stopResponseFlag = false;
		}
	};

	const exportToJson = () => {
		const now = Math.floor(Date.now() / 1000);

		// Convert flat messages array to history map format
		const messagesMap: Record<string, any> = {};
		let currentId: string | null = null;
		let parentId: string | null = null;

		// Add system message if present
		if (system) {
			const systemId = uuidv4();
			messagesMap[systemId] = {
				id: systemId,
				parentId: null,
				childrenIds: [],
				role: 'system',
				content: system,
				timestamp: now
			};
			parentId = systemId;
		}

		// Add conversation messages
		for (const msg of messages) {
			const msgId = uuidv4();

			// Link parent to child
			if (parentId && messagesMap[parentId]) {
				messagesMap[parentId].childrenIds.push(msgId);
			}

			messagesMap[msgId] = {
				id: msgId,
				parentId: parentId,
				childrenIds: [],
				role: msg.role,
				content: msg.content,
				timestamp: now,
				...(msg.role === 'assistant' && selectedModelId ? { model: selectedModelId } : {})
			};

			currentId = msgId;
			parentId = msgId;
		}

		const exportData = {
			chat: {
				title: $i18n.t('Playground Chat'),
				models: [selectedModelId],
				params: system ? { system } : {},
				history: {
					messages: messagesMap,
					currentId
				}
			},
			meta: {},
			pinned: false,
			created_at: now,
			updated_at: now
		};

		const blob = new Blob([JSON.stringify([exportData], null, 2)], {
			type: 'application/json'
		});
		saveAs(blob, `playground-chat-${Date.now()}.json`);
		toast.success($i18n.t('Chat exported successfully'));
	};

	const downloadTxt = () => {
		let chatText = '';

		// Add system message if present
		if (system) {
			chatText += `### SYSTEM\n${system}\n\n`;
		}

		// Add conversation messages
		for (const msg of messages) {
			chatText += `### ${msg.role.toUpperCase()}\n${msg.content}\n\n`;
		}

		const blob = new Blob([chatText.trim()], {
			type: 'text/plain'
		});
		saveAs(blob, `playground-chat-${Date.now()}.txt`);
		toast.success($i18n.t('Chat exported successfully'));
	};

	onMount(async () => {
		if ($user?.role !== 'admin') {
			await goto('/');
		}

		selectedModelId =
			resolveDefaultModelIds(
				$baseModels,
				$settings?.models,
				$config?.default_models?.split(','),
				$config?.fallback_default_models?.split(',')
			)[0] ?? '';
		loaded = true;
	});
</script>

<Modal ariaLabel={$i18n.t('Controls')} size="sm" bind:show={showControls}>
	<div class="text-base-700 dark:text-base-100">
		<div class="flex justify-between px-4 pt-3 pb-1">
			<div class="text-sm font-medium self-center">{$i18n.t('Controls')}</div>
			<button
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				aria-label={$i18n.t('Close')}
				on:click={() => {
					showControls = false;
				}}
			>
				<XMark className="size-4" />
			</button>
		</div>
		<div class="px-4.5 pb-5 overflow-y-auto max-h-[70vh]">
			<AdvancedParams admin={$user?.role === 'admin'} custom={true} bind:params />
		</div>
	</div>
</Modal>

<div class=" flex flex-col justify-between w-full overflow-y-auto h-full">
	<div class="mx-auto w-full md:px-0 h-full relative">
		<div class=" flex flex-col h-full px-2.5">
			<div class="flex w-full items-center gap-1.5">
				<Collapsible
					className="w-full flex-1"
					bind:open={showSystem}
					buttonClassName="w-full rounded-lg text-sm border border-base-100/30 dark:border-base-850/30 w-full py-1 px-1.5"
					grow={true}
				>
					<div class="flex gap-2 justify-between items-center">
						<div class=" shrink-0 font-normal ms-1.5">
							{$i18n.t('System Instructions')}
						</div>

						{#if !showSystem && system.trim()}
							<div class=" flex-1 text-base-500 line-clamp-1">
								{system}
							</div>
						{/if}

						<div class="shrink-0">
							<button
								type="button"
								class="p-1.5 bg-transparent hover:bg-base-0/5 transition rounded-lg"
								aria-label={$i18n.t('System Instructions')}
								aria-expanded={showSystem}
							>
								{#if showSystem}
									<ChevronUp className="size-3.5" />
								{:else}
									<Pencil className="size-3.5" />
								{/if}
							</button>
						</div>
					</div>

					<div slot="content">
						<div class="pt-1 px-1.5">
							<textarea
								bind:this={systemTextareaElement}
								class="w-full h-full bg-transparent resize-none outline-hidden text-sm"
								bind:value={system}
								placeholder={$i18n.t("You're a helpful assistant.")}
								aria-label={$i18n.t('System Instructions')}
								on:input={() => {
									resizeSystemTextarea();
								}}
								rows="4"
							/>
						</div>
					</div>
				</Collapsible>

				<Dropdown>
					<button
						class="p-1.5 text-sm font-normal bg-transparent hover:bg-base-100 dark:hover:bg-base-800 text-base-500 dark:text-base-400 transition rounded-lg"
						aria-label={$i18n.t('More options')}
					>
						<EllipsisHorizontal className="size-3.5" />
					</button>

					<div slot="content">
						<DropdownMenu className="min-w-[12.5rem]">
							<DropdownSub contentClass="select-none z-50">
								<button
									slot="trigger"
									class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none hover:bg-base-50/40 dark:hover:bg-base-800/40"
								>
									<Download className="size-3.5" strokeWidth="1.5" />
									<div class="flex items-center">{$i18n.t('Download')}</div>
								</button>
								<button
									class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none hover:bg-base-50/40 dark:hover:bg-base-800/40"
									disabled={messages.length === 0}
									on:click={() => {
										exportToJson();
									}}
								>
									<div class="flex items-center line-clamp-1">
										{$i18n.t('Export chat (.json)')}
									</div>
								</button>
								<button
									class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none hover:bg-base-50/40 dark:hover:bg-base-800/40"
									disabled={messages.length === 0}
									on:click={() => {
										downloadTxt();
									}}
								>
									<div class="flex items-center line-clamp-1">{$i18n.t('Plain text (.txt)')}</div>
								</button>
							</DropdownSub>
						</DropdownMenu>
					</div>
				</Dropdown>
			</div>

			<div
				class=" pb-2.5 flex flex-col justify-between w-full flex-auto overflow-auto h-0"
				id="messages-container"
				bind:this={messagesContainerElement}
			>
				<div class=" h-full w-full flex flex-col">
					<div class="flex-1 p-1">
						<Messages bind:messages />
					</div>
				</div>
			</div>

			<div class="pb-3">
				<div
					class="border border-base-100/30 dark:border-base-850/30 w-full px-3 py-2.5 rounded-xl"
				>
					<div class="py-0.5">
						<!-- $i18n.t('a user') -->
						<!-- $i18n.t('an assistant') -->
						<textarea
							bind:value={message}
							class=" w-full h-full bg-transparent resize-none outline-hidden text-sm"
							placeholder={$i18n.t(`Enter {{role}} message here`, {
								role: role === 'user' ? $i18n.t('a user') : $i18n.t('an assistant')
							})}
							aria-label={$i18n.t(`Enter {{role}} message here`, {
								role: role === 'user' ? $i18n.t('a user') : $i18n.t('an assistant')
							})}
							on:input={(e) => {
								e.target.style.height = '';
								e.target.style.height = Math.min(e.target.scrollHeight, 150) + 'px';
							}}
							on:focus={(e) => {
								e.target.style.height = '';
								e.target.style.height = Math.min(e.target.scrollHeight, 150) + 'px';
							}}
							rows="2"
						/>
					</div>

					<div
						class="flex justify-between flex-col sm:flex-row items-start sm:items-center gap-2 mt-2"
					>
						<div class="shrink-0">
							<button
								type="button"
								class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-100 px-2.5 text-xs font-normal text-base-800 transition hover:bg-base-100/70 disabled:opacity-60 dark:bg-base-850 dark:text-base-0 dark:hover:bg-base-850/60 {($settings?.highContrastMode ??
								false)
									? ''
									: 'outline-hidden'}"
								on:click={() => {
									role = role === 'user' ? 'assistant' : 'user';
								}}
							>
								{#if role === 'user'}
									{$i18n.t('User')}
								{:else}
									{$i18n.t('Assistant')}
								{/if}
								<span class="sr-only"
									>{role === 'user'
										? $i18n.t('Switch to Assistant role')
										: $i18n.t('Switch to User role')}</span
								>
							</button>
						</div>

						<div class="flex items-center justify-between gap-2 w-full sm:w-auto">
							<div class="flex-1">
								<select
									class=" bg-transparent border border-base-100/30 dark:border-base-850/30 rounded-lg py-1 px-2 -mx-0.5 text-sm outline-hidden w-full"
									aria-label={$i18n.t('Model')}
									bind:value={selectedModelId}
								>
									{#each $baseModels as model}
										<option value={model.id} class="bg-base-50 dark:bg-base-700"
											>{model.name}</option
										>
									{/each}
								</select>
							</div>

							<button
								class="p-1.5 text-sm font-normal bg-transparent hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg {showControls
									? 'text-base-1000 dark:text-base-0'
									: 'text-base-500 dark:text-base-400'}"
								aria-label={$i18n.t('Controls')}
								id="playground-controls-toggle"
								on:click={() => {
									showControls = !showControls;
								}}
							>
								<AdjustmentsHorizontal className="size-3.5" />
							</button>

							<div class="flex gap-2 shrink-0">
								{#if !loading}
									<button
										disabled={message === ''}
										class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-100 px-2.5 text-xs font-normal text-base-800 transition hover:bg-base-100/70 disabled:opacity-60 dark:bg-base-850 dark:text-base-0 dark:hover:bg-base-850/60 disabled:cursor-not-allowed"
										on:click={() => {
											addHandler();
											role = role === 'user' ? 'assistant' : 'user';
										}}
									>
										{$i18n.t('Add')}
									</button>

									<button
										class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
										on:click={() => {
											submitHandler();
										}}
									>
										{$i18n.t('Run')}
									</button>
								{:else}
									<button
										class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
										on:click={() => {
											stopResponse();
										}}
									>
										{$i18n.t('Cancel')}
									</button>
								{/if}
							</div>
						</div>
					</div>
				</div>
			</div>
		</div>
	</div>
</div>
