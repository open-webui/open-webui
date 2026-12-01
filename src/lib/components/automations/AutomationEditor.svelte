<script lang="ts">
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl, tab: pageTab } = getPageContext();

	import { formatSchedule } from '$lib/utils/schedule';
	import { onMount, onDestroy, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import { slide } from 'svelte/transition';
	import { quintOut } from 'svelte/easing';
	import { copyToClipboard } from '$lib/utils';
	import type { AppLayoutContext } from '$lib/types';

	import dayjs from 'dayjs';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	import type i18nType from '$lib/i18n';

	import {
		WEBUI_NAME,
		baseModels,
		channels,
		config,
		folders,
		mobile,
		showSidebar,
		socket,
		user,
		type AgentModel
	} from '$lib/stores';
	import { getMachines, type MachineServer } from '$lib/apis/machines';
	import { getFolders } from '$lib/apis/folders';
	import { getChannels } from '$lib/apis/channels';

	import {
		getAutomationById,
		updateAutomationAccessGrants,
		toggleAutomationById,
		runAutomationById,
		deleteAutomationById,
		getAutomationRuns,
		getAutomationModels,
		startsNew,
		repliesInThread,
		updateAutomationById,
		regenerateAutomationToken,
		getAutomationHookUrl,
		getRunVariables,
		type AutomationForm,
		type AutomationResponse,
		type AutomationRunModel
	} from '$lib/apis/automations';

	import AutomationModal from '$lib/components/AutomationModal.svelte';
	import AutomationItemHeaderActions from '$lib/components/automations/AutomationItemHeaderActions.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Calendar from '$lib/components/icons/Calendar.svelte';
	import Sparkles from '$lib/components/icons/Sparkles.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import ScheduleTrigger from '$lib/components/automations/ScheduleTrigger.svelte';
	import ClockRotateRight from '$lib/components/icons/ClockRotateRight.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ModelDropdown from '$lib/components/automations/ModelDropdown.svelte';
	import DestinationDropdown from '$lib/components/automations/DestinationDropdown.svelte';
	import MachineDropdown from '$lib/components/automations/MachineDropdown.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import LinkIcon from '$lib/components/icons/Link.svelte';
	import InputVariablesModal from '$lib/components/chat/MessageInput/InputVariablesModal.svelte';
	import CodeEditor from '$lib/components/common/CodeEditor.svelte';
	import CodeEditorModal from '$lib/components/common/CodeEditorModal.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import CodeBracket from '$lib/components/icons/CodeBracket.svelte';
	import AccessControlModal from '$lib/components/workspace/common/AccessControlModal.svelte';

	dayjs.extend(localizedFormat);

	const i18n: typeof i18nType = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	export let automation: AutomationResponse;

	let is_active = automation.is_active;

	// Every run uses the owner's account, so only the owner changes what it does. Anyone it's
	// shared with for editing renames, reschedules, pauses and runs it; viewers only look.
	$: canEdit = automation.user_id === $user?.id;
	$: canManage = canEdit || !!automation.write_access;
	$: canShare = canEdit || $user?.role === 'admin';
	let showAccessControlModal = false;
	let accessGrants: any[] = [];
	$: accessGrants = automation.access_grants ?? [];

	let loading = false;
	let showDeleteConfirm = false;
	let showCloneModal = false;

	// The page is the editor: fields start from the saved automation, Save appears once they differ.
	let name = '';
	let prompt = '';
	let code = '';
	let action_type: 'prompt' | 'code' = 'prompt';
	let showActionTypeMenu = false;
	let showCodeEditor = false;
	let expandedRunId: string | null = null;
	let selectedTab: 'overview' | 'runs' = 'overview';
	const actionTypes: ('prompt' | 'code')[] = ['prompt', 'code'];
	// Like the model editor's system prompt: a saved prompt starts collapsed.
	let showPrompt = true;
	// Collapsing (and its Show more / Show less toggle) only applies when the prompt is longer
	// than the five-line preview; a hidden copy of the preview tells us whether it gets cut off.
	let promptMeasureEl: HTMLDivElement | null = null;
	let promptClamped = false;
	const measurePrompt = () => {
		if (!promptMeasureEl) return;
		promptClamped = promptMeasureEl.scrollHeight > promptMeasureEl.clientHeight + 1;
	};
	$: if (promptMeasureEl) {
		void prompt;
		tick().then(measurePrompt);
	}
	// Code shows in a small editor; a long program starts collapsed like a long prompt.
	let showCode = false;
	$: codeClamped = code.split('\n').length > 8;

	onMount(() => {
		const observer = new ResizeObserver(measurePrompt);
		if (promptMeasureEl) observer.observe(promptMeasureEl);
		return () => observer.disconnect();
	});
	let model_id = '';
	let folder_id = '';
	let target_type: 'chat' | 'channel' = 'chat';
	let channel_id = '';
	let start_new = true;
	let reply_in_thread = true;
	let machineServerId = '';
	let machineCwd = '';
	let machines: MachineServer[] = [];
	let agentModels: AgentModel[] = [];
	// One card per schedule, then the webhook's card when it is on.
	type TriggerCard = { fields?: ScheduleTrigger; frequency?: string; showMenu?: boolean };
	let scheduleRows: TriggerCard[] = [];
	const webhookCard: TriggerCard = {};
	let scheduleTick = 0;
	// The stored rules as the schedule fields rebuild them, so an untouched schedule is not a change.
	let savedRrules: string[] = [];
	let webhookEnabled = false;
	let webhookAllowGet = false;
	// A local date and time, as the datetime input holds it; empty means it never expires.
	let expiresAt = '';
	$: savedExpiresAt = automation.expires_at
		? dayjs(automation.expires_at / 1_000_000).format('YYYY-MM-DDTHH:mm')
		: '';
	$: allowWebhook = !!$config?.features?.enable_automation_webhooks;
	$: hookUrl = getAutomationHookUrl(automation);
	$: triggerCards = [...scheduleRows, ...(webhookEnabled ? [webhookCard] : [])];
	$: triggerKinds = [
		{ key: 'SCHEDULE', label: $i18n.t('Schedule'), icon: ClockRotateRight },
		{ key: 'ONCE', label: $i18n.t('Once'), icon: Calendar },
		{ key: 'CUSTOM', label: $i18n.t('Custom'), icon: CodeBracket },
		{ key: 'WEBHOOK', label: $i18n.t('Webhook'), icon: LinkIcon }
	];
	const kindOf = (card: TriggerCard) =>
		card === webhookCard
			? 'WEBHOOK'
			: card.frequency === 'ONCE' || card.frequency === 'CUSTOM'
				? card.frequency
				: 'SCHEDULE';

	const setTriggerKind = async (card: TriggerCard, kind: string) => {
		card.showMenu = false;
		if (kind === kindOf(card)) return;
		if (kind === 'WEBHOOK') {
			scheduleRows = scheduleRows.filter((other) => other !== card);
			webhookEnabled = true;
		} else if (card === webhookCard) {
			webhookEnabled = false;
			scheduleRows = [...scheduleRows, { frequency: kind === 'SCHEDULE' ? 'DAILY' : kind }];
		} else {
			card.frequency = kind === 'SCHEDULE' ? 'DAILY' : kind;
			scheduleRows = scheduleRows;
		}
		await tick();
		scheduleTick++;
	};

	const removeTrigger = (card: TriggerCard) => {
		if (card === webhookCard) webhookEnabled = false;
		else scheduleRows = scheduleRows.filter((other) => other !== card);
		scheduleTick++;
	};
	let saving = false;
	let fieldsReady = false;

	async function resetFields(source: AutomationResponse) {
		name = source.name;
		prompt = source.data.action.type === 'prompt' ? source.data.action.prompt : '';
		code = source.data.action.type === 'code' ? source.data.action.code : '';
		action_type = source.data.action.type;
		model_id = source.data.action.model_id;
		folder_id = source.folder_id ?? '';
		target_type = source.data.action.target?.type === 'channel' ? 'channel' : 'chat';
		channel_id = source.data.action.target?.channel_id ?? '';
		start_new = startsNew(source.data.action.target);
		reply_in_thread = repliesInThread(source.data.action.target);
		machineServerId = source.data.action.machine?.server_id ?? '';
		machineCwd = source.data.action.machine?.cwd ?? '';
		webhookEnabled = source.data.triggers.some((trigger) => trigger.type === 'webhook');
		webhookAllowGet = source.data.triggers.some(
			(trigger) => trigger.type === 'webhook' && !!trigger.allow_get
		);
		expiresAt = source.expires_at
			? dayjs(source.expires_at / 1_000_000).format('YYYY-MM-DDTHH:mm')
			: '';
		const rrules = source.data.triggers.flatMap((trigger) =>
			trigger.type === 'schedule' ? [trigger.rrule] : []
		);
		scheduleRows = rrules.map(() => ({}));
		await tick();
		scheduleRows.forEach((row, i) => row.fields?.parseRrule(rrules[i]));
		savedRrules = rrules.map((rrule, i) => scheduleRows[i].fields?.buildRrule?.() ?? rrule);
		scheduleTick++;
		fieldsReady = true;
	}

	const rrulesNow = (_tick: number) =>
		scheduleRows.map((row) => row.fields?.buildRrule?.() ?? '').filter(Boolean);
	$: dirty =
		fieldsReady &&
		(name.trim() !== automation.name ||
			prompt.trim() !==
				(automation.data.action.type === 'prompt' ? automation.data.action.prompt : '') ||
			code !== (automation.data.action.type === 'code' ? automation.data.action.code : '') ||
			action_type !== automation.data.action.type ||
			model_id !== automation.data.action.model_id ||
			(folder_id || '') !== (automation.folder_id ?? '') ||
			target_type !== (automation.data.action.target?.type === 'channel' ? 'channel' : 'chat') ||
			channel_id !== (automation.data.action.target?.channel_id ?? '') ||
			start_new !== startsNew(automation.data.action.target) ||
			reply_in_thread !== repliesInThread(automation.data.action.target) ||
			machineServerId !== (automation.data.action.machine?.server_id ?? '') ||
			machineCwd.trim() !== (automation.data.action.machine?.cwd ?? '') ||
			JSON.stringify(rrulesNow(scheduleTick)) !== JSON.stringify(savedRrules) ||
			webhookEnabled !== automation.data.triggers.some((trigger) => trigger.type === 'webhook') ||
			(webhookEnabled &&
				webhookAllowGet !==
					automation.data.triggers.some(
						(trigger) => trigger.type === 'webhook' && !!trigger.allow_get
					)) ||
			expiresAt !== savedExpiresAt);

	// Agent models depend on the chosen machine, as in the automation modal.
	let modelRequest = 0;
	$: void loadAgentModels(machineServerId, machineCwd, target_type);
	async function loadAgentModels(machineId: string, cwd: string, target: string) {
		const request = ++modelRequest;
		agentModels = [];
		// Only the owner picks the model, through the owner's machine.
		if (!machineId || target !== 'chat' || automation.user_id !== $user?.id) return;
		try {
			const available = await getAutomationModels(
				localStorage.token,
				machineId,
				cwd.trim(),
				automation.id
			);
			if (request === modelRequest) agentModels = available;
		} catch (error: any) {
			if (request === modelRequest) toast.error(error?.detail ?? String(error));
		}
	}

	const saveHandler = async () => {
		if (
			!name.trim() ||
			(action_type === 'prompt' ? !prompt.trim() : !code.trim()) ||
			!model_id.trim()
		) {
			toast.error($i18n.t('Name, prompt, and model are required'));
			return;
		}
		if (target_type === 'channel' && !channel_id) {
			toast.error($i18n.t('Channel is required'));
			return;
		}
		const rrules = scheduleRows.map((row) => row.fields?.buildRrule() ?? '');
		if (scheduleRows.some((row, i) => row.frequency === 'CUSTOM' && !rrules[i].trim())) {
			toast.error($i18n.t('Invalid value') + ': ' + $i18n.t('Custom schedule'));
			return;
		}
		const storedRrules = automation.data.triggers.flatMap((trigger) =>
			trigger.type === 'schedule' ? [trigger.rrule] : []
		);
		saving = true;
		try {
			const form: AutomationForm = {
				name: name.trim(),
				folder_id: target_type === 'channel' ? null : folder_id || null,
				data: {
					triggers: [
						// An untouched schedule keeps its stored start date.
						...rrules.filter(Boolean).map((rrule) => ({
							type: 'schedule' as const,
							rrule: storedRrules[savedRrules.indexOf(rrule)] ?? rrule
						})),
						...(webhookEnabled ? [{ type: 'webhook' as const, allow_get: webhookAllowGet }] : [])
					],
					action: {
						// A code action's tools go back as they are; the server works them out again.
						...(action_type === 'code'
							? automation.data.action.type === 'code'
								? { ...automation.data.action, code }
								: { type: 'code' as const, code, tools: [] }
							: { type: 'prompt' as const, prompt: prompt.trim() }),
						model_id: model_id.trim(),
						machine: machineServerId
							? { server_id: machineServerId, cwd: machineCwd.trim() || undefined }
							: undefined,
						target:
							target_type === 'channel'
								? { type: 'channel', channel_id, new_thread: start_new, reply_in_thread }
								: { type: 'chat', new_chat: start_new }
					}
				},
				meta: automation.meta ?? undefined,
				is_active,
				expires_at: expiresAt
					? expiresAt === savedExpiresAt
						? automation.expires_at
						: dayjs(expiresAt).valueOf() * 1_000_000
					: null
			};
			await updateAutomationById(localStorage.token, automation.id, form);
			await editSavedHandler();
			await resetFields(automation);
			toast.success($i18n.t('Automation updated'));
		} catch (error: any) {
			toast.error(error?.detail ?? String(error));
		} finally {
			saving = false;
		}
	};

	const RUNS_PAGE_SIZE = 20;
	let runs: AutomationRunModel[] = [];
	let runsDirection: 'desc' | 'asc' = 'desc';
	let linkedRun: AutomationRunModel | null = null;
	$: visibleRuns =
		linkedRun && !runs.some((run) => run.id === linkedRun?.id)
			? [...runs, linkedRun].sort((a, b) =>
					runsDirection === 'asc' ? a.created_at - b.created_at : b.created_at - a.created_at
				)
			: runs;
	let linkedRunId = '';
	let alive = true;
	// A run that finishes while this is open updates its state and activity.
	const runFinishedHandler = (data: { automation_id?: string }) => {
		if (data?.automation_id === automation.id) void editSavedHandler();
	};
	onMount(() => {
		$socket?.on('automation:result', runFinishedHandler);
	});
	onDestroy(() => {
		alive = false;
		$socket?.off('automation:result', runFinishedHandler);
	});
	$: if (($pageUrl.searchParams.get('run') ?? '') !== linkedRunId) {
		linkedRunId = $pageUrl.searchParams.get('run') ?? '';
		void revealRun(linkedRunId);
	}
	async function revealRun(id: string) {
		linkedRun = null;
		if (!id) return;
		try {
			const response = await fetch(
				`${WEBUI_API_BASE_URL}/automations/${encodeURIComponent(automation.id)}/runs/${encodeURIComponent(id)}`,
				{ headers: { Authorization: `Bearer ${localStorage.token}` } }
			);
			if (!response.ok) throw new Error($i18n.t('Run not found'));
			const run = await response.json();
			if (!alive || linkedRunId !== id) return;
			linkedRun = run;
			await tick();
			document.getElementById('inbox-automation-run')?.scrollIntoView({ block: 'center' });
		} catch (error) {
			if (alive && linkedRunId === id) toast.error(String(error));
		}
	}
	let runsLoading = false;
	let hasMoreRuns = true;
	let runsPage = 0;
	// Bumped on every fresh load so a slower, older response can't overwrite a newer one.
	let runsRequest = 0;
	let foldersLoaded = false;
	let channelsLoaded = false;

	const ensureFolders = async () => {
		if (foldersLoaded || ($folders ?? []).length > 0) return;
		const res = await getFolders(localStorage.token).catch(() => null);
		if (res) folders.set(res);
		foldersLoaded = true;
	};

	const ensureChannels = async () => {
		if (channelsLoaded || ($channels ?? []).length > 0) return;
		const res = await getChannels(localStorage.token).catch(() => null);
		if (res) channels.set(res);
		channelsLoaded = true;
	};

	const formatTime = (ts: number | null): string => {
		if (!ts) return '-';
		return new Date(ts / 1_000_000).toLocaleString($i18n.language, {
			month: 'short',
			day: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	};

	const formatNextRun = (ts: number | null): string => {
		if (!ts) return $i18n.t('Not scheduled');
		const d = dayjs(ts / 1_000_000).locale($i18n.language);
		if (d.isSame(dayjs().locale($i18n.language), 'day'))
			return `${$i18n.t('Today at')} ${d.format('LT')}`;
		return d.format('L LT');
	};

	const formatDate = (ts: number): string =>
		dayjs(ts / 1_000_000)
			.locale($i18n.language)
			.format('ll');

	// A run's chat opens beside the page as a tab, like chats from a folder.
	const openRun = (run: AutomationRunModel) => {
		if (!run.chat_id) return;
		if (run.chat_id.startsWith('channel:')) {
			goto(`/channels/${run.chat_id.replace('channel:', '')}`);
			return;
		}
		const href = `/c/${run.chat_id}`;
		if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: automation.name });
		else goto(href);
	};

	const copyLinkHandler = async () => {
		const copied = await copyToClipboard(`${window.location.origin}/automations/${automation.id}`);
		if (copied) toast.success($i18n.t('Copied link to clipboard'));
	};

	const toggleHandler = async () => {
		const previousState = automation.is_active;
		const res = await toggleAutomationById(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (res) {
			is_active = res.is_active;
			automation = res;
		} else {
			is_active = previousState;
		}
	};

	let showVariablesModal = false;
	let runVariables: Record<string, any> = {};

	const runNowHandler = async () => {
		if (loading) return;
		runVariables = getRunVariables(
			automation.data.action.type === 'prompt' ? automation.data.action.prompt : ''
		);
		// Variables are written into the owner's prompt; others run it with the defaults.
		if (Object.keys(runVariables).length > 0 && canEdit) {
			showVariablesModal = true;
			return;
		}
		await run();
	};

	const regenerateHookUrlHandler = async () => {
		const res = await regenerateAutomationToken(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (res) {
			automation = res;
			toast.success($i18n.t('New URL created. The old one no longer works.'));
		}
	};

	const run = async (variables?: Record<string, any>) => {
		loading = true;
		const res = await runAutomationById(localStorage.token, automation.id, variables).catch(
			(err) => {
				toast.error(`${err}`);
				return null;
			}
		);
		if (res) {
			automation = res;
			toast.success($i18n.t('Automation triggered'));
			setTimeout(() => loadRuns(false), 2000);
		}
		loading = false;
	};

	const editSavedHandler = async () => {
		const updated = await getAutomationById(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});

		if (updated) {
			automation = updated;
			is_active = updated.is_active;
			await loadRuns();
		}
	};

	const deleteHandler = async () => {
		const res = await deleteAutomationById(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (res) {
			toast.success($i18n.t(`Deleted {{name}}`, { name: automation.name }));
			goto('/automations');
		}
	};

	const loadRuns = async (loadMore = false) => {
		if (loadMore && (runsLoading || !hasMoreRuns)) return;

		const request = loadMore ? runsRequest : ++runsRequest;
		runsLoading = true;

		// hasMoreRuns keeps its value until the response arrives, so the "Automation created"
		// row doesn't blink out on every reload.
		if (!loadMore) runsPage = 0;

		try {
			const fetchedRuns =
				(await getAutomationRuns(
					localStorage.token,
					automation.id,
					runsPage * RUNS_PAGE_SIZE,
					// One extra row tells us whether another page exists without an empty "Show more".
					RUNS_PAGE_SIZE + 1,
					runsDirection,
					runsQuery.trim(),
					runsStatus
				)) ?? [];
			if (request !== runsRequest) return;
			const pageRuns = fetchedRuns.slice(0, RUNS_PAGE_SIZE);
			runs = loadMore ? [...runs, ...pageRuns] : pageRuns;
			hasMoreRuns = fetchedRuns.length > RUNS_PAGE_SIZE;
			runsPage++;
		} catch {
			if (request !== runsRequest) return;
			if (!loadMore) {
				runs = [];
				hasMoreRuns = false;
			}
		}
		runsLoading = false;
	};

	let runsSortMenuOpen = false;
	let runsQuery = '';
	let runsStatus: '' | 'success' | 'error' = '';
	let runsSearchTimer: ReturnType<typeof setTimeout>;
	const searchRuns = () => {
		clearTimeout(runsSearchTimer);
		runs = [];
		runsLoading = true;
		runsSearchTimer = setTimeout(() => loadRuns(), 300);
	};
	const menuLabel = 'px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500';
	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';
	$: runsSortOptions = [
		{ value: 'desc' as const, label: $i18n.t('Newest first') },
		{ value: 'asc' as const, label: $i18n.t('Oldest first') }
	];
	const setRunsDirection = (direction: 'desc' | 'asc') => {
		runsSortMenuOpen = false;
		if (runsDirection === direction) return;
		runsDirection = direction;
		void loadRuns();
	};

	onMount(async () => {
		is_active = automation.is_active;

		await resetFields(automation);
		showPrompt = !prompt.trim();
		await ensureFolders();
		await ensureChannels();
		machines = await getMachines(localStorage.token).catch(() => []);
		await loadRuns();
	});

	import PageTitle from '$lib/components/common/PageTitle.svelte';

	const rowClass =
		'flex h-7 items-center gap-2 rounded-lg px-2 transition-colors hover:bg-base-50 dark:hover:bg-base-850/50';
	const labelClass =
		'flex w-[5.375rem] shrink-0 items-center gap-1.5 text-xs text-base-500 dark:text-base-400';
	const valueClass = 'text-xs text-base-700 dark:text-base-300';
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={(automation.name || $i18n.t('Automation')) + ' / ' + $WEBUI_NAME} />

<DeleteConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete automation?')}
	on:confirm={deleteHandler}
>
	<div class="text-sm text-base-500 truncate">
		{$i18n.t('This will delete')} <span class="">{automation.name}</span>.
	</div>
</DeleteConfirmDialog>

<InputVariablesModal
	bind:show={showVariablesModal}
	variables={runVariables}
	title={$i18n.t('Run {{name}}', { name: automation.name })}
	onSave={(values) => run(values)}
/>

{#if canShare}
	<AccessControlModal
		bind:show={showAccessControlModal}
		bind:accessGrants
		accessRoles={['read', 'write']}
		share={$user?.permissions?.sharing?.automations || $user?.role === 'admin'}
		sharePublic={false}
		shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) || $user?.role === 'admin'}
		allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
			$user?.role === 'admin'}
		onChange={async () => {
			try {
				automation = await updateAutomationAccessGrants(
					localStorage.token,
					automation.id,
					accessGrants
				);
				toast.success($i18n.t('Saved'));
			} catch (error) {
				accessGrants = automation.access_grants ?? [];
				toast.error(`${error}`);
			}
		}}
	/>
{/if}

<CodeEditorModal
	bind:show={showCodeEditor}
	value={code}
	lang="python"
	title={name || $i18n.t('Code')}
	onChange={(value: string) => {
		code = value;
	}}
	onSave={saveHandler}
/>

<AutomationModal
	bind:show={showCloneModal}
	cloneFrom={{ ...automation, name: $i18n.t('{{name}} (Copy)', { name: automation.name }) }}
	on:save={(e) => e.detail?.id && goto(`/automations/${e.detail.id}`)}
/>

<div class="h-full overflow-y-auto scrollbar-hidden">
	<div class="w-full px-2.5 pb-12 md:px-3.5">
		<!-- One centered column, like an issue: name, prompt, properties, then activity. -->
		<div>
			<div class="flex h-7 items-center gap-1">
				{#if $mobile && !pageTab}
					<div class="{$showSidebar ? 'md:hidden' : ''} -ml-1 flex flex-none items-center">
						<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
							<button
								id="sidebar-toggle-button"
								class="flex size-7 items-center justify-center text-base-400 transition"
								aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								on:click={() => {
									showSidebar.set(!$showSidebar);
								}}
								type="button"
							>
								<SidebarIcon className="size-4" />
							</button>
						</Tooltip>
					</div>
				{/if}
				<div class="w-full min-w-0 flex items-center">
					<Tooltip content={$i18n.t('Back')} className="flex shrink-0 ml-px md:-ml-1">
						<button
							class="flex h-6 w-4 items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							aria-label={$i18n.t('Back')}
							type="button"
							on:click={() => goto('/automations')}
						>
							<ChevronLeft className="size-3" strokeWidth="2" />
						</button>
					</Tooltip>
					<input
						class="w-full min-w-0 ml-0.5 text-sm font-normal bg-transparent outline-hidden"
						bind:value={name}
						readonly={!canManage}
						aria-label={$i18n.t('Name')}
						placeholder={$i18n.t('Automation name')}
					/>
				</div>
				<AutomationItemHeaderActions
					{loading}
					{dirty}
					{saving}
					runNowHandler={canManage ? runNowHandler : null}
					{copyLinkHandler}
					{saveHandler}
					duplicateHandler={() => (showCloneModal = true)}
					shareHandler={canShare ? () => (showAccessControlModal = true) : null}
					deleteHandler={canShare ? () => (showDeleteConfirm = true) : null}
				/>
			</div>
			{#if !canEdit}
				<div class="mt-0.5 text-[0.6875rem] text-base-400 dark:text-base-500">
					{$i18n.t('Shared by {{name}}', {
						name: automation.user?.name ?? $i18n.t('Deleted User')
					})}
					· {canManage ? $i18n.t('Write') : $i18n.t('Read')}
				</div>
			{/if}
			<div class="flex items-center">
				<div
					role="tablist"
					aria-label={automation.name}
					class="flex items-center gap-0.5 md:gap-1 text-sm font-normal pt-0.5 pb-1"
				>
					<button
						role="tab"
						aria-selected={selectedTab === 'overview'}
						class="min-w-fit px-1 text-sm inline-flex items-center gap-1 {selectedTab === 'overview'
							? 'text-base-900 dark:text-base-100'
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
						on:click={() => (selectedTab = 'overview')}>{$i18n.t('Overview')}</button
					>
					<button
						role="tab"
						aria-selected={selectedTab === 'runs'}
						class="min-w-fit px-1 text-sm inline-flex items-center gap-1 {selectedTab === 'runs'
							? 'text-base-900 dark:text-base-100'
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
						on:click={() => (selectedTab = 'runs')}>{$i18n.t('Run history')}</button
					>
				</div>
			</div>
			{#if selectedTab === 'overview'}
				<div class="mx-1 py-1">
					<div class="mb-1 text-[0.6875rem] text-base-400 dark:text-base-500">
						{$i18n.t('Triggers')}
					</div>
					<div class="-mx-2">
						{#each triggerCards as card (card)}
							{@const kind = triggerKinds.find((option) => option.key === kindOf(card))}
							<div
								class="group flex items-start gap-2 rounded-lg px-2 transition-colors hover:bg-base-50 dark:hover:bg-base-850/50"
								inert={!(card === webhookCard ? canEdit : canManage) || undefined}
							>
								<div class="flex h-7 w-[5.375rem] shrink-0 items-center">
									<Dropdown bind:show={card.showMenu} align="start" sideOffset={4}>
										<button
											type="button"
											aria-label={$i18n.t('Trigger')}
											class="flex min-w-0 items-center gap-1.5 text-xs text-base-500 transition-colors hover:text-base-800 dark:text-base-400 dark:hover:text-base-200"
										>
											<svelte:component this={kind?.icon} className="size-3 shrink-0" />
											<span class="truncate">{kind?.label}</span>
										</button>
										<div slot="content">
											<DropdownMenu className="min-w-[9.375rem]">
												{#each triggerKinds.filter((option) => option.key !== 'WEBHOOK' || card === webhookCard || (canEdit && allowWebhook && !webhookEnabled)) as option (option.key)}
													<button
														type="button"
														class="flex h-7 w-full select-none items-center gap-2 rounded-lg px-2 text-xs transition hover:bg-base-50/40 dark:hover:bg-base-0/4"
														on:click={() => setTriggerKind(card, option.key)}
													>
														<svelte:component this={option.icon} className="size-3 shrink-0" />
														<span class="flex-1 text-left">{option.label}</span>
														{#if option.key === kind?.key}
															<Check className="size-3 text-base-500 dark:text-base-400" />
														{/if}
													</button>
												{/each}
											</DropdownMenu>
										</div>
									</Dropdown>
								</div>

								<div class="min-w-0 flex-1">
									{#if card === webhookCard}
										<div class="flex min-h-7 min-w-0 items-center gap-2">
											{#if hookUrl}
												<button
													type="button"
													class="min-w-0 truncate text-left font-mono text-[0.6875rem] text-base-700 transition-colors hover:text-base-900 dark:text-base-300 dark:hover:text-base-0"
													title={$i18n.t('Copy')}
													on:click={async () => {
														if (await copyToClipboard(hookUrl)) toast.success($i18n.t('Copied'));
													}}>{hookUrl}</button
												>
												<button
													type="button"
													class="shrink-0 text-xs text-base-400 transition-colors hover:text-base-800 dark:text-base-500 dark:hover:text-base-200"
													on:click={regenerateHookUrlHandler}>{$i18n.t('Regenerate')}</button
												>
											{:else}
												<span class="text-xs text-base-400 dark:text-base-500"
													>{$i18n.t('The URL appears once saved.')}</span
												>
											{/if}
										</div>
										<div class="flex min-h-7 items-center gap-x-1">
											<span class="mr-1 text-xs text-base-400 dark:text-base-500"
												>{$i18n.t('Allow GET')}</span
											>
											<Switch bind:state={webhookAllowGet} ariaLabel={$i18n.t('Allow GET')} />
										</div>
									{:else}
										<ScheduleTrigger
											bind:this={card.fields}
											bind:frequency={card.frequency}
											fallbackStart={dayjs(automation.created_at / 1_000_000).format('YYYY-MM-DD')}
											onChange={() => scheduleTick++}
										/>
									{/if}
								</div>

								<div class="flex h-7 shrink-0 items-center">
									<Tooltip content={$i18n.t('Remove trigger')}>
										<button
											type="button"
											class="flex size-5 items-center justify-center rounded text-base-400 opacity-0 transition hover:text-base-800 focus-visible:opacity-100 group-hover:opacity-100 dark:text-base-500 dark:hover:text-base-200"
											aria-label={$i18n.t('Remove trigger')}
											on:click={() => removeTrigger(card)}
										>
											<XMark className="size-3" />
										</button>
									</Tooltip>
								</div>
							</div>
						{:else}
							{#if !canManage}
								<div class={rowClass}>
									<span class="text-xs text-base-400 dark:text-base-500"
										>{$i18n.t('No triggers')}</span
									>
								</div>
							{/if}
						{/each}

						{#if canManage}
							<button
								type="button"
								class="{rowClass} w-full text-xs text-base-400 hover:text-base-800 dark:text-base-500 dark:hover:text-base-200"
								on:click={async () => {
									scheduleRows = [...scheduleRows, {}];
									await tick();
									scheduleTick++;
								}}
							>
								<Plus className="size-3" strokeWidth="2" />
								{$i18n.t('Add trigger')}
							</button>
						{/if}
						<div class={rowClass}>
							<span class={labelClass}
								><Calendar className="size-3 shrink-0" />{$i18n.t('Expires')}</span
							>
							<div class="flex min-w-0 flex-1 items-center gap-1" inert={!canEdit || undefined}>
								<input
									type="datetime-local"
									class="min-w-0 flex-1 bg-transparent text-xs text-base-700 outline-hidden dark:text-base-300 dark:[color-scheme:dark]"
									aria-label={$i18n.t('Expires')}
									bind:value={expiresAt}
								/>
								{#if expiresAt}
									<button
										type="button"
										class="flex size-4 shrink-0 items-center justify-center rounded-full text-base-400 hover:text-base-700 dark:hover:text-base-200"
										aria-label={$i18n.t('Clear')}
										on:click={() => (expiresAt = '')}
									>
										<XMark className="size-3" strokeWidth="2" />
									</button>
								{/if}
							</div>
						</div>
					</div>

					<div class="mt-6 mb-1 text-[0.6875rem] text-base-400 dark:text-base-500">
						{$i18n.t('Action')}
					</div>
					<div class="-mx-2">
						<div class={rowClass}>
							<span class={labelClass}
								><CodeBracket className="size-3 shrink-0" />{$i18n.t('Action')}</span
							>
							<div class="flex min-w-0 flex-1 items-center gap-2" inert={!canEdit || undefined}>
								<Dropdown bind:show={showActionTypeMenu} align="start" sideOffset={4}>
									<button
										type="button"
										aria-label={$i18n.t('Action')}
										class="flex w-fit min-w-0 items-center text-left text-xs font-normal leading-6 text-base-700 dark:text-base-300"
									>
										{action_type === 'code' ? $i18n.t('Code') : $i18n.t('Prompt')}
									</button>
									<div slot="content">
										<DropdownMenu className="min-w-[9.375rem]">
											{#each actionTypes as value (value)}
												<button
													type="button"
													class="flex h-7 w-full select-none items-center gap-2 rounded-lg px-2 text-xs transition hover:bg-base-50/40 dark:hover:bg-base-0/4"
													on:click={() => {
														action_type = value;
														showActionTypeMenu = false;
													}}
												>
													<span class="flex-1 text-left"
														>{value === 'code' ? $i18n.t('Code') : $i18n.t('Prompt')}</span
													>
													{#if action_type === value}
														<Check className="size-3 text-base-500 dark:text-base-400" />
													{/if}
												</button>
											{/each}
										</DropdownMenu>
									</div>
								</Dropdown>
								{#if action_type === 'code' && canEdit}
									<button
										class="shrink-0 text-xs text-base-500 transition-colors hover:text-base-900 hover:underline dark:hover:text-base-0"
										type="button"
										on:click={() => {
											showCodeEditor = true;
										}}
									>
										{$i18n.t('Edit')}
									</button>
								{/if}
							</div>
						</div>
					</div>
					<div class="mt-3 text-[0.6875rem] text-base-400 dark:text-base-500">
						{action_type === 'code' ? $i18n.t('Code') : $i18n.t('Prompt')}
					</div>
					{#if action_type === 'code'}
						<div class="relative mt-1 {showCode || !codeClamped ? '' : 'max-h-40 overflow-hidden'}">
							<CodeEditor
								value={code}
								lang="python"
								readOnly={!canEdit}
								ariaLabel={$i18n.t('Code')}
								className="text-xs"
								onChange={(value) => {
									code = value;
								}}
							/>
							{#if codeClamped && !showCode}
								<div
									class="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-white to-transparent dark:from-base-900"
								></div>
								<button
									type="button"
									class="absolute bottom-0 left-1/2 -translate-x-1/2 text-xs text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
									on:click={() => (showCode = true)}>{$i18n.t('Expand')}</button
								>
							{/if}
						</div>
						{#if codeClamped && showCode}
							<button
								class="mt-1 block text-xs text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
								type="button"
								on:click={() => (showCode = false)}>{$i18n.t('Collapse')}</button
							>
						{/if}
					{:else}
						<div class="relative">
							<div
								bind:this={promptMeasureEl}
								aria-hidden="true"
								class="pointer-events-none invisible absolute inset-x-0 top-0 line-clamp-5 whitespace-pre-wrap break-words text-xs font-normal leading-relaxed"
							>
								{prompt}
							</div>
						</div>
						{#if showPrompt || !promptClamped}
							<Textarea
								className="mt-1 w-full resize-none overflow-hidden bg-transparent text-xs font-normal leading-relaxed text-base-700 outline-hidden placeholder:text-base-400 dark:text-base-300 dark:placeholder:text-base-500"
								bind:value={prompt}
								readonly={!canEdit}
								rows={1}
								ariaLabel={$i18n.t('Instructions')}
								placeholder={$i18n.t('Enter prompt here.')}
							/>
						{:else}
							<div class="relative">
								<button
									type="button"
									aria-label={$i18n.t('Instructions')}
									aria-expanded={false}
									on:click={() => {
										showPrompt = true;
									}}
									class="mt-1 w-full cursor-text text-start line-clamp-5 whitespace-pre-wrap break-words text-xs font-normal leading-relaxed text-base-700 dark:text-base-300"
								>
									{prompt}
								</button>
								<div
									class="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-white to-transparent dark:from-base-900"
								></div>
								<button
									type="button"
									class="absolute bottom-0 left-1/2 -translate-x-1/2 text-xs text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
									on:click={() => (showPrompt = true)}>{$i18n.t('Expand')}</button
								>
							</div>
						{/if}
						{#if promptClamped && showPrompt}
							<button
								class="mt-1 block text-xs text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
								type="button"
								on:click={() => (showPrompt = false)}>{$i18n.t('Collapse')}</button
							>
						{/if}
					{/if}

					<div class="mt-6 mb-1 text-[0.6875rem] text-base-400 dark:text-base-500">
						{$i18n.t('Properties')}
					</div>
					<div class="-mx-2">
						<div class={rowClass}>
							<span class={labelClass}>
								<svg class="size-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true"
									><circle cx="8" cy="8" r="5.75" stroke="currentColor" stroke-width="1.5" /><path
										d="M8 2.25a5.75 5.75 0 0 1 0 11.5z"
										fill="currentColor"
									/></svg
								>{$i18n.t('Status')}
							</span>
							<span class="min-w-0 truncate {valueClass}"
								>{is_active ? $i18n.t('Active') : $i18n.t('Paused')}</span
							>
							<Switch
								state={is_active}
								disabled={!canManage}
								on:change={toggleHandler}
								ariaLabel={is_active ? $i18n.t('Active') : $i18n.t('Paused')}
							/>
						</div>

						<div class={rowClass}>
							<span class={labelClass}
								><Sparkles className="size-3 shrink-0" />{$i18n.t('Model')}</span
							>
							<div class="min-w-0 flex-1" inert={!canEdit || undefined}>
								<ModelDropdown
									bind:model_id
									items={[...$baseModels, ...agentModels]}
									plain
									side="bottom"
									align="start"
								/>
							</div>
						</div>

						<div class={rowClass}>
							<span class={labelClass}
								><Folder className="size-3 shrink-0" />{$i18n.t('Destination')}</span
							>
							<div class="min-w-0 flex-1" inert={!canEdit || undefined}>
								<DestinationDropdown
									bind:target_type
									bind:channel_id
									bind:folder_id
									bind:start_new
									bind:reply_in_thread
									folders={$folders}
									channels={$channels}
									plain
									side="bottom"
									align="start"
								/>
							</div>
						</div>

						<div class={rowClass}>
							<span class={labelClass}
								><Icon name="terminal" size={12} class="shrink-0" />{$i18n.t('Machine')}</span
							>
							<div class="min-w-0 flex-1" inert={!canEdit || undefined}>
								<MachineDropdown
									{machines}
									bind:machineServerId
									bind:machineCwd
									plain
									side="bottom"
									align="start"
								/>
							</div>
						</div>
					</div>

					{#if action_type === 'code' || automation.next_run_at || automation.data.triggers.some((trigger) => trigger.type === 'schedule') || automation.last_run_at}
						<div class="mt-6 mb-1 text-[0.6875rem] text-base-400 dark:text-base-500">
							{$i18n.t('Runtime')}
						</div>
						<div class="-mx-2">
							{#if action_type === 'code' && automation.data.action.type === 'code'}
								<div class={rowClass}>
									<span class={labelClass}
										><Icon name="tools" size={12} class="shrink-0" />{$i18n.t('Tools')}</span
									>
									<span class="min-w-0 truncate {valueClass}"
										>{automation.data.action.tools
											.map((tool) => `${tool.namespace}.${tool.name}`)
											.join(', ') || $i18n.t('None')}</span
									>
								</div>

								<div class="{rowClass} !h-auto min-h-7 items-start py-1.5">
									<span class={labelClass}
										><Cube className="size-3 shrink-0" />{$i18n.t('State')}</span
									>
									{#if automation.state == null || JSON.stringify(automation.state) === '{}' || JSON.stringify(automation.state) === '[]'}
										<span class="text-xs text-base-400 dark:text-base-500">{$i18n.t('Empty')}</span>
									{:else if automation.state.constructor === Object}
										<div class="grid min-w-0 flex-1 grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
											{#each Object.entries(automation.state) as [key, value]}
												<span class="text-base-400 dark:text-base-500">{key}</span>
												{#if value !== null && typeof value === 'object'}
													<!-- Nested objects and lists read better indented. -->
													<pre
														class="min-w-0 whitespace-pre-wrap break-words font-mono text-[0.6875rem] {valueClass}">{JSON.stringify(
															value,
															null,
															2
														)}</pre>
												{:else}
													<span
														class="min-w-0 truncate font-mono text-[0.6875rem] {valueClass}"
														title={JSON.stringify(value, null, 2)}
														>{typeof value === 'string' ? value : JSON.stringify(value)}</span
													>
												{/if}
											{/each}
										</div>
									{:else}
										<pre
											class="min-w-0 flex-1 whitespace-pre-wrap break-words font-mono text-[0.6875rem] {valueClass}">{JSON.stringify(
												automation.state,
												null,
												2
											)}</pre>
									{/if}
								</div>
							{/if}

							<div
								class={rowClass}
								class:hidden={!automation.next_run_at &&
									!automation.data.triggers.some((trigger) => trigger.type === 'schedule')}
							>
								<span class={labelClass}>
									<svg
										class="size-3 shrink-0"
										viewBox="0 0 16 16"
										fill="none"
										stroke="currentColor"
										stroke-width="1.5"
										aria-hidden="true"
										><circle cx="8" cy="8" r="5.75" /><path d="M8 5v3l2 1.5" /></svg
									>{$i18n.t('Next run')}
								</span>
								<!-- localisation keys kept from the previous runs list (so they don't get automatically removed):
								{$i18n.t('Runs')}
								{$i18n.t('Last run')}
								{$i18n.t('No runs yet')}
								{$i18n.t('View chat')}
								{$i18n.t('View channel')}
							-->
								<span
									class="min-w-0 flex-1 truncate text-xs {is_active
										? 'text-base-700 dark:text-base-300'
										: 'text-base-400 dark:text-base-500'}"
									>{is_active ? formatNextRun(automation.next_run_at) : $i18n.t('Paused')}</span
								>
							</div>

							{#if automation.last_run_at}
								<div class={rowClass}>
									<span class={labelClass}>
										<svg
											class="size-3 shrink-0"
											viewBox="0 0 16 16"
											fill="none"
											stroke="currentColor"
											stroke-width="1.5"
											aria-hidden="true"
											><circle cx="8" cy="8" r="5.75" /><path d="M8 5v3l2 1.5" /></svg
										>{$i18n.t('Last run')}
									</span>
									<span class="min-w-0 flex-1 truncate {valueClass}"
										>{formatNextRun(automation.last_run_at)}</span
									>
								</div>
							{/if}
						</div>
					{/if}

					<div class="mt-3 text-[0.6875rem] text-base-400 dark:text-base-500">
						{$i18n.t('Created {{date}}', { date: formatDate(automation.created_at) })} · {$i18n.t(
							'Updated {{date}}',
							{ date: formatDate(automation.updated_at) }
						)}
					</div>
				</div>
			{/if}
		</div>

		<!-- What happened: the latest runs (newest first by default), a page at a time. -->
		{#if selectedTab === 'runs'}
			<section class="mx-1 pb-1">
				<div class="mb-1 flex h-7 items-center gap-1">
					<label
						class="flex h-full min-w-0 flex-1 items-center gap-2 text-base-400 dark:text-base-500"
					>
						<Icon name="search" size={14} class="shrink-0" />
						<input
							class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
							bind:value={runsQuery}
							on:input={searchRuns}
							on:keydown={(event) => {
								if (event.isComposing || event.keyCode === 229) return;
								if (event.key === 'Escape' && runsQuery) {
									runsQuery = '';
									searchRuns();
								}
							}}
							aria-label={$i18n.t('Search runs')}
							placeholder={$i18n.t('Search runs')}
							maxlength="500"
						/>
						{#if runsQuery}
							<button
								type="button"
								class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
								aria-label={$i18n.t('Clear search')}
								on:click={() => {
									runsQuery = '';
									searchRuns();
								}}
							>
								<XMark className="size-3" strokeWidth="2" />
							</button>
						{/if}
					</label>
					<Dropdown align="end">
						<button
							type="button"
							class="{iconButton} {runsStatus ? 'text-base-800 dark:text-base-100' : ''}"
							aria-label={$i18n.t('Filter')}
							title={$i18n.t('Filter')}
						>
							<svg
								class="size-3.75"
								viewBox="0 0 16 16"
								fill="none"
								stroke="currentColor"
								stroke-width="1.5"
								stroke-linecap="round"
								aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
							>
							{#if runsStatus}
								<span
									class="absolute -right-0.5 -top-0.5 size-1.5 rounded-full bg-base-800 dark:bg-base-100"
								></span>
							{/if}
						</button>
						<DropdownMenu slot="content" className="w-44">
							<div class={menuLabel}>{$i18n.t('Status')}</div>
							{#each [['', 'All'], ['success', 'Succeeded'], ['error', 'Failed']] as const as [value, label]}
								<button
									type="button"
									role="menuitemradio"
									aria-checked={runsStatus === value}
									on:click={() => {
										runsStatus = value;
										runs = [];
										void loadRuns();
									}}
								>
									<span class="flex-1 text-left">{$i18n.t(label)}</span>
									{#if runsStatus === value}<Check className="size-3! shrink-0" />{/if}
								</button>
							{/each}
						</DropdownMenu>
					</Dropdown>
					<Dropdown bind:show={runsSortMenuOpen} align="end" sideOffset={4}>
						<Tooltip content={$i18n.t('Sort')}>
							<button type="button" class={iconButton} aria-label={$i18n.t('Sort')}>
								<Icon name="sort" size={13} strokeWidth={1.4} />
							</button>
						</Tooltip>

						<div slot="content">
							<DropdownMenu className="min-w-[9.375rem]">
								{#each runsSortOptions as option (option.value)}
									<button
										type="button"
										class="flex h-7 w-full select-none items-center gap-2 rounded-lg px-2 text-xs transition hover:bg-base-50/40 dark:hover:bg-base-0/4"
										on:click={() => setRunsDirection(option.value)}
									>
										<span class="flex-1 text-left">{option.label}</span>
										{#if runsDirection === option.value}
											<Check className="size-3 text-base-500 dark:text-base-400" />
										{/if}
									</button>
								{/each}
							</DropdownMenu>
						</div>
					</Dropdown>
				</div>
				<div class="-mx-2">
					{#if runsDirection === 'asc' && !runsQuery && !runsStatus}
						<div class="flex h-7 items-center gap-2 px-2 text-xs">
							<Plus className="size-3 shrink-0 text-base-400 dark:text-base-500" strokeWidth="2" />
							<span class="text-base-700 dark:text-base-300">{$i18n.t('Automation created')}</span>
							<span class="shrink-0 tabular-nums text-base-400 dark:text-base-500"
								>· {formatTime(automation.created_at)}</span
							>
						</div>
					{/if}
					{#if runsLoading && visibleRuns.length === 0}
						<div class="flex px-2 py-3"><Spinner className="size-3.5" /></div>
					{:else if visibleRuns.length === 0 && (runsQuery || runsStatus)}
						<div class="flex h-7 items-center px-2 text-xs text-base-500 dark:text-base-400">
							{$i18n.t('No results found')}
						</div>
					{/if}
					{#each visibleRuns as run (run.id)}
						<button
							id={run.id === linkedRun?.id ? 'inbox-automation-run' : undefined}
							type="button"
							class="flex h-7 w-full items-center gap-2 rounded-lg px-2 text-left text-xs transition-colors enabled:hover:bg-base-50 dark:enabled:hover:bg-base-850/50 {run.id ===
							linkedRun?.id
								? 'bg-base-50 dark:bg-base-850/50'
								: ''}"
							disabled={!run.chat_id && !run.output}
							aria-expanded={run.chat_id ? undefined : expandedRunId === run.id}
							on:click={() => {
								// A run that sent a prompt opens its chat; a code run without one shows its output.
								if (run.chat_id) openRun(run);
								else expandedRunId = expandedRunId === run.id ? null : run.id;
							}}
						>
							<span
								class="flex shrink-0 text-base-400 dark:text-base-500"
								aria-label={run.status === 'success' ? $i18n.t('Succeeded') : $i18n.t('Failed')}
							>
								{#if run.status === 'success'}<Check className="size-3" />{:else}<XMark
										className="size-3"
									/>{/if}
							</span>
							<span
								class="min-w-0 truncate text-base-700 dark:text-base-300"
								title={run.error ?? ''}
							>
								{run.status === 'success'
									? run.chat_id
										? $i18n.t('Ran')
										: $i18n.t('Checked')
									: run.error
										? `${$i18n.t('Failed')}: ${run.error}`
										: $i18n.t('Failed')}
							</span>
							<span class="shrink-0 tabular-nums text-base-400 dark:text-base-500"
								>· {formatTime(run.created_at)}</span
							>
							{#if !run.chat_id && run.output}
								<ChevronRight
									className="ml-auto size-3 shrink-0 text-base-400 transition-transform duration-200 dark:text-base-500 {expandedRunId ===
									run.id
										? 'rotate-90'
										: ''}"
								/>
							{/if}
						</button>
						{#if expandedRunId === run.id && run.output}
							<!-- What the code printed and returned, under the run's text. -->
							<pre
								transition:slide={{ duration: 300, easing: quintOut, axis: 'y' }}
								class="pl-7 pr-2 pt-1 pb-1.5 text-xs text-base-700 dark:text-base-300 whitespace-pre-wrap break-words font-mono max-h-80 overflow-y-auto">{run.output}</pre>
						{/if}
					{/each}
					{#if runsLoading && runs.length > 0}
						<div class="flex px-2 py-2"><Spinner className="size-3.5" /></div>
					{:else if hasMoreRuns && runs.length > 0}
						<button
							type="button"
							class="flex h-7 w-full items-center rounded-lg px-2 text-left text-xs text-base-500 transition-colors hover:bg-base-50 hover:text-base-700 dark:text-base-400 dark:hover:bg-base-850/50 dark:hover:text-base-300"
							on:click={() => loadRuns(true)}
						>
							{$i18n.t('Show more')}
						</button>
					{/if}
					{#if runsDirection === 'desc' && !runsQuery && !runsStatus && (!hasMoreRuns || (!runsLoading && runs.length === 0))}
						<div class="flex h-7 items-center gap-2 px-2 text-xs">
							<Plus className="size-3 shrink-0 text-base-400 dark:text-base-500" strokeWidth="2" />
							<span class="text-base-700 dark:text-base-300">{$i18n.t('Automation created')}</span>
							<span class="shrink-0 tabular-nums text-base-400 dark:text-base-500"
								>· {formatTime(automation.created_at)}</span
							>
						</div>
					{/if}
				</div>
			</section>
		{/if}
	</div>
</div>
