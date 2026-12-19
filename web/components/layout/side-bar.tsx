import { ChatContext } from '@/app/chat-context';
import {
  assignConversationCategory,
  createConversationCategory,
  delDialogue,
  deleteConversationCategory,
  getChatHistory,
  getConversationCategoryTree,
  getDialogueList,
  renameConversationCategory,
} from '@/client/api/request';
import { apiInterceptors } from '@/client/api/tools/interceptors';
import { DarkSvg, ModelSvg, SunnySvg } from '@/components/icons';
import AnalysisPromptSettings from '@/new-components/layout/AnalysisPromptSettings';
import ProductWordmark from '@/new-components/layout/ProductWordmark';
import UserBar from '@/new-components/layout/UserBar';
import type { CategorizedConversation, ConversationCategory } from '@/types/chat';
import {
  TASK_HISTORY_UPDATED_EVENT,
  getChatHistoryPreview,
  questionPreview,
  type ChatHistoryPreview,
} from '@/utils/chat-history-preview';
import { APP_NAME } from '@/utils/constants/branding';
import { STORAGE_LANG_KEY, STORAGE_THEME_KEY } from '@/utils/constants/index';
import Icon, {
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  GlobalOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  MoreOutlined,
  PlusOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { Dropdown, Input, Modal, Popover, Skeleton, Tooltip, message } from 'antd';
import cls from 'classnames';
import moment from 'moment';
import 'moment/locale/zh-cn';
import Image from 'next/image';
import Link from 'next/link';
import { useRouter } from 'next/router';
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

type RouteItem = {
  key: string;
  name: string;
  iconSrc: string;
  activeIconSrc?: string;
  path: string;
  isActive?: boolean;
};

function smallMenuItemStyle(active?: boolean) {
  return `flex items-center justify-center mx-auto rounded w-14 h-14 text-xl hover:bg-blue-50/50 dark:hover:bg-blue-900/10 transition-colors cursor-pointer ${
    active ? 'bg-blue-50 text-blue-600 dark:bg-blue-900/20 dark:text-blue-400 shadow-sm' : ''
  }`;
}

function SidebarPictureIcon({
  src,
  activeSrc,
  active,
  alt,
  size = 32,
}: {
  src: string;
  activeSrc?: string;
  active?: boolean;
  alt: string;
  size?: number;
}) {
  return <Image src={active && activeSrc ? activeSrc : src} alt={alt} width={size} height={size} />;
}

const FOLDER_PAGE_SIZE = 10;
const folderKey = (id: number | null) => (id === null ? 'uncategorized' : String(id));

function SideBar() {
  const { isMenuExpand, setIsMenuExpand, mode, setMode } = useContext(ChatContext);
  const router = useRouter();
  const { pathname } = router;
  const isModelActive = pathname.startsWith('/construct/models');
  const { t, i18n } = useTranslation();
  const [dialogueList, setDialogueList] = useState<CategorizedConversation[]>([]);
  const [categories, setCategories] = useState<ConversationCategory[]>([]);
  const [defaultCategoryId, setDefaultCategoryId] = useState<number | null>(null);
  const [loadingDialogues, setLoadingDialogues] = useState(false);
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(() => new Set(['uncategorized']));
  const [folderLimits, setFolderLimits] = useState<Record<string, number>>({});
  const [categoryDialogOpen, setCategoryDialogOpen] = useState(false);
  const [editingCategory, setEditingCategory] = useState<ConversationCategory | null>(null);
  const [categoryDraft, setCategoryDraft] = useState('');
  const [savingCategory, setSavingCategory] = useState(false);
  const [taskPreviews, setTaskPreviews] = useState<Record<string, ChatHistoryPreview>>({});
  const previewCache = useRef(new Map<string, { modified?: string; preview: ChatHistoryPreview }>());
  const previewRequest = useRef(0);

  const fetchDialogueList = useCallback(async () => {
    const request = ++previewRequest.current;
    setLoadingDialogues(true);
    try {
      const { data } = await getConversationCategoryTree();
      if (!data.success || !data.data) throw new Error(data.err_msg || 'Unable to load categories');
      if (request !== previewRequest.current) return;
      setCategories(data.data.categories);
      setDefaultCategoryId(data.data.default_category_id ?? null);
      setDialogueList(data.data.conversations);
    } catch (error) {
      // A static frontend can be refreshed before its backend has restarted.
      // In that case keep the existing recent conversations visible.
      console.warn('Failed to fetch conversation categories', error);
      const [, data] = await apiInterceptors(getDialogueList());
      if (request === previewRequest.current && Array.isArray(data)) {
        setDialogueList(
          data.filter(item => item.chat_mode === 'chat_react_agent').map(item => ({ ...item, category_id: null })),
        );
      }
    } finally {
      if (request === previewRequest.current) setLoadingDialogues(false);
    }
  }, []);

  const folders = useMemo(() => {
    const groups = new Map<number | null, CategorizedConversation[]>();
    dialogueList.forEach(conversation => {
      const id = conversation.category_id;
      const key = categories.some(category => category.id === id) ? id : null;
      const members = groups.get(key) || [];
      members.push(conversation);
      groups.set(key, members);
    });
    const uncategorized = groups.get(null) || [];
    return [
      ...categories.map(category => ({ ...category, conversations: groups.get(category.id) || [] })),
      ...(uncategorized.length ? [{ id: null, name: t('category_uncategorized'), conversations: uncategorized }] : []),
    ];
  }, [categories, dialogueList, t]);

  const visibleTasks = useMemo(
    () =>
      folders.flatMap(folder => {
        const key = folderKey(folder.id);
        return expandedFolders.has(key) ? folder.conversations.slice(0, folderLimits[key] || FOLDER_PAGE_SIZE) : [];
      }),
    [folders, expandedFolders, folderLimits],
  );

  const openFolder = useCallback((id: number | null) => {
    setExpandedFolders(previous => new Set([...previous, folderKey(id)]));
  }, []);

  useEffect(() => {
    if (defaultCategoryId !== null) openFolder(defaultCategoryId);
  }, [defaultCategoryId, openFolder]);

  const selectedConversation = dialogueList.find(conversation => conversation.conv_uid === router.query.id);
  const draftCategoryId = Number(router.query.category);
  const activeFolderId =
    selectedConversation?.category_id ??
    (router.query.new && !router.query.id && Number.isSafeInteger(draftCategoryId) && draftCategoryId > 0
      ? draftCategoryId
      : defaultCategoryId);
  useEffect(() => {
    if (router.query.id || router.query.new) openFolder(activeFolderId);
  }, [activeFolderId, openFolder, router.query.id, router.query.new]);
  useEffect(() => {
    if (!router.query.id) return;
    const activeFolder = folders.find(folder => folder.id === activeFolderId);
    const taskIndex = activeFolder?.conversations.findIndex(task => task.conv_uid === router.query.id) ?? -1;
    if (taskIndex >= FOLDER_PAGE_SIZE) {
      const key = folderKey(activeFolderId);
      const limit = Math.ceil((taskIndex + 1) / FOLDER_PAGE_SIZE) * FOLDER_PAGE_SIZE;
      setFolderLimits(previous => (previous[key] >= limit ? previous : { ...previous, [key]: limit }));
    }
  }, [activeFolderId, folders, router.query.id]);

  useEffect(() => {
    if (!isMenuExpand) return;
    let cancelled = false;
    const loadPreviews = async () => {
      const missing = visibleTasks.filter(task => {
        const cached = previewCache.current.get(task.conv_uid);
        return !cached || cached.modified !== task.gmt_modified;
      });
      for (let index = 0; index < missing.length && !cancelled; index += 4) {
        await Promise.all(
          missing.slice(index, index + 4).map(async task => {
            try {
              const { data: history } = await getChatHistory(task.conv_uid);
              if (cancelled || !history.success || !Array.isArray(history.data)) return;
              const preview = getChatHistoryPreview(history.data);
              previewCache.current.set(task.conv_uid, { modified: task.gmt_modified, preview });
              setTaskPreviews(previous => ({ ...previous, [task.conv_uid]: preview }));
            } catch (error) {
              console.warn('Failed to load task preview', error);
            }
          }),
        );
      }
    };
    void loadPreviews();
    return () => {
      cancelled = true;
    };
  }, [isMenuExpand, visibleTasks]);

  const openCategoryDialog = (category: ConversationCategory | null = null) => {
    setEditingCategory(category);
    setCategoryDraft(category?.name || '');
    setCategoryDialogOpen(true);
  };

  const saveCategory = async () => {
    const name = categoryDraft.trim();
    if (!name || savingCategory) return;
    setSavingCategory(true);
    try {
      const [error, category] = await apiInterceptors(
        editingCategory ? renameConversationCategory(editingCategory.id, name) : createConversationCategory(name),
      );
      if (error || !category) return;
      setCategories(previous =>
        [...previous.filter(item => item.id !== category.id), category].sort((a, b) => a.id - b.id),
      );
      openFolder(category.id);
      setCategoryDialogOpen(false);
      setIsMenuExpand(true);
    } finally {
      setSavingCategory(false);
    }
  };

  const deleteCategory = (category: ConversationCategory) => {
    Modal.confirm({
      title: t('category_delete_confirm', { name: category.name }),
      content: t('category_delete_description'),
      okText: t('category_delete'),
      cancelText: t('cancel'),
      okType: 'danger',
      onOk: async () => {
        const [error, deleted] = await apiInterceptors(deleteConversationCategory(category.id));
        if (error || !deleted) return;
        if (!router.query.id && router.query.category === String(category.id)) {
          const query = { ...router.query };
          delete query.category;
          void router.replace({ pathname: '/', query });
        }
        await fetchDialogueList();
        message.success(t('category_deleted_folder'));
      },
    });
  };

  const startConversation = (categoryId: number | null) => {
    openFolder(categoryId);
    void router.push({
      pathname: '/',
      query: {
        new: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        ...(categoryId !== null ? { category: String(categoryId) } : {}),
      },
    });
  };

  const moveConversation = async (conversationId: string, categoryId: number | null) => {
    const [error, assigned] = await apiInterceptors(assignConversationCategory(conversationId, categoryId));
    if (error || !assigned) return;
    setDialogueList(previous =>
      previous.map(item => (item.conv_uid === conversationId ? { ...item, category_id: categoryId } : item)),
    );
    openFolder(categoryId);
    message.success(t('category_moved'));
  };

  const handleDeleteDialogue = useCallback(
    async (convUid: string) => {
      try {
        const [err, , response] = await apiInterceptors(delDialogue(convUid));
        if (!err && response?.success) {
          setDialogueList(prev => prev.filter(d => d.conv_uid !== convUid));
          previewCache.current.delete(convUid);
          message.success(t('category_deleted'));
        }
      } catch (error) {
        console.error('Failed to delete dialogue', error);
      }
    },
    [t],
  );

  const categoryDialog = (
    <Modal
      title={t(editingCategory ? 'category_rename' : 'category_new')}
      open={categoryDialogOpen}
      onOk={saveCategory}
      onCancel={() => setCategoryDialogOpen(false)}
      confirmLoading={savingCategory}
      okButtonProps={{ disabled: !categoryDraft.trim() }}
      okText={t('confirm')}
      cancelText={t('cancel')}
      destroyOnClose
    >
      <Input
        autoFocus
        value={categoryDraft}
        placeholder={t('category_name')}
        maxLength={80}
        onChange={event => setCategoryDraft(event.target.value)}
        onPressEnter={() => void saveCategory()}
      />
    </Modal>
  );

  const formatRelativeTime = useCallback((dateStr?: string) => {
    if (!dateStr) return '';
    const date = new Date(dateStr);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);
    if (diffMins < 1) return '刚刚';
    if (diffMins < 60) return `${diffMins}分钟前`;
    if (diffHours < 24) return `${diffHours}小时前`;
    if (diffDays < 7) return `${diffDays}天前`;
    return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' });
  }, []);

  const handleToggleMenu = useCallback(() => {
    setIsMenuExpand(!isMenuExpand);
  }, [isMenuExpand, setIsMenuExpand]);

  const handleToggleTheme = useCallback(() => {
    const theme = mode === 'light' ? 'dark' : 'light';
    setMode(theme);
    localStorage.setItem(STORAGE_THEME_KEY, theme);
  }, [mode, setMode]);

  const handleChangeLang = useCallback(() => {
    const language = i18n.language === 'en' ? 'zh' : 'en';
    i18n.changeLanguage(language);
    if (language === 'zh') moment.locale('zh-cn');
    if (language === 'en') moment.locale('en');
    localStorage.setItem(STORAGE_LANG_KEY, language);
  }, [i18n]);

  const functions = useMemo(() => {
    const items: RouteItem[] = [
      {
        key: 'datasources',
        name: t('datasources'),
        isActive: pathname.startsWith('/construct/database'),
        iconSrc: '/pictures/datasource.svg',
        activeIconSrc: '/pictures/datasource_active.svg',
        path: '/construct/database',
      },
      {
        key: 'knowledge',
        name: t('knowledge'),
        isActive: pathname.startsWith('/construct/knowledge'),
        iconSrc: '/pictures/knowledge_sidebar.svg',
        activeIconSrc: '/pictures/knowledge_sidebar_active.svg',
        path: '/construct/knowledge',
      },
    ];
    return items;
  }, [t, pathname]);

  useEffect(() => {
    const language = i18n.language;
    if (language === 'zh') moment.locale('zh-cn');
    if (language === 'en') moment.locale('en');
  }, [i18n.language]);

  useEffect(() => {
    if (isMenuExpand) fetchDialogueList();
    const refreshTasks = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      previewCache.current.delete(id);
      if (isMenuExpand) fetchDialogueList();
    };
    window.addEventListener(TASK_HISTORY_UPDATED_EVENT, refreshTasks);
    return () => {
      previewRequest.current += 1;
      window.removeEventListener(TASK_HISTORY_UPDATED_EVENT, refreshTasks);
    };
  }, [fetchDialogueList, isMenuExpand]);

  // ============ COLLAPSED SIDEBAR ============
  if (!isMenuExpand) {
    return (
      <div className='flex flex-col justify-between pt-4 h-screen bg-bar dark:bg-[#232734] animate-fade animate-duration-300'>
        {categoryDialog}
        <div>
          <div className='flex flex-col items-center pb-2'>
            <Link href='/' className='flex justify-center items-center pb-2'>
              <Image src='/LOGO_SMALL.png' alt={APP_NAME} width={40} height={40} />
            </Link>
            <Tooltip title={t('Show_Sidebar') || '展开侧栏'} placement='right'>
              <div
                onClick={handleToggleMenu}
                className='flex items-center justify-center w-7 h-7 rounded-md text-gray-400 hover:text-gray-600 hover:bg-gray-200 dark:hover:bg-gray-700 dark:hover:text-gray-300 cursor-pointer transition-colors'
              >
                <MenuUnfoldOutlined style={{ fontSize: 14 }} />
              </div>
            </Tooltip>
          </div>
          <div className='flex flex-col gap-4 items-center'>
            <Tooltip title={t('category_new')} placement='right'>
              <button
                type='button'
                aria-label={t('category_new')}
                onClick={() => openCategoryDialog()}
                className={smallMenuItemStyle()}
              >
                <PlusOutlined />
              </button>
            </Tooltip>
            {functions.map(item => (
              <Link key={item.key} className='h-12 flex items-center' href={item.path}>
                <Tooltip title={item.name} placement='right'>
                  <div className={smallMenuItemStyle(item.isActive)}>
                    <SidebarPictureIcon
                      src={item.iconSrc}
                      activeSrc={item.activeIconSrc}
                      active={item.isActive}
                      alt={`${item.key}_icon`}
                    />
                  </div>
                </Tooltip>
              </Link>
            ))}
            <AnalysisPromptSettings collapsed />
          </div>
          <div className='flex flex-col gap-4 items-center mt-4'>
            <Link href='/construct/models' className='h-12 flex items-center'>
              <Tooltip title={t('model_manage')} placement='right'>
                <div className={smallMenuItemStyle(isModelActive)}>
                  <Icon component={ModelSvg} className='text-2xl' />
                </div>
              </Tooltip>
            </Link>
          </div>
        </div>
        <div className='py-4'>
          <UserBar onlyAvatar />
          <Tooltip title={t(isMenuExpand ? 'Close_Sidebar' : 'Show_Sidebar')} placement='right'>
            <div className={smallMenuItemStyle()} onClick={handleToggleMenu}>
              <MenuUnfoldOutlined />
            </div>
          </Tooltip>
        </div>
      </div>
    );
  }

  // ============ EXPANDED SIDEBAR ============
  return (
    <div className='flex flex-col h-screen w-[240px] min-w-[240px] px-4 pt-4 bg-bar dark:bg-[#232734] animate-fade animate-duration-300'>
      {categoryDialog}
      {/* LOGO + Collapse Toggle */}
      <div className='flex items-center justify-between p-2 pb-4'>
        <Link href='/' className='flex items-center'>
          <ProductWordmark />
        </Link>
        <Tooltip title={t('Close_Sidebar') || '收起侧栏'}>
          <div
            onClick={handleToggleMenu}
            className='flex items-center justify-center w-7 h-7 rounded-md text-gray-400 hover:text-gray-600 hover:bg-gray-200 dark:hover:bg-gray-700 dark:hover:text-gray-300 cursor-pointer transition-colors'
          >
            <MenuFoldOutlined style={{ fontSize: 14 }} />
          </div>
        </Tooltip>
      </div>

      <button
        type='button'
        onClick={() => openCategoryDialog()}
        className='flex items-center justify-center gap-2 px-4 py-2.5 mb-4 bg-black dark:bg-white dark:text-black text-white rounded-xl text-sm font-medium hover:opacity-90 transition-opacity cursor-pointer'
      >
        <PlusOutlined className='text-xs' />
        <span>{t('category_new')}</span>
      </button>

      {/* Functions */}
      <div className='flex flex-col gap-1'>
        {functions.map(item => (
          <Link
            href={item.path}
            className={cls(
              'flex items-center w-full h-12 px-4 cursor-pointer hover:bg-blue-50/50 dark:hover:bg-blue-900/10 hover:rounded-xl',
              {
                'bg-blue-50 rounded-xl text-blue-600 dark:bg-blue-900/20 dark:text-blue-400': item.isActive,
              },
            )}
            key={item.key}
          >
            <div className='mr-3'>
              <SidebarPictureIcon
                src={item.iconSrc}
                activeSrc={item.activeIconSrc}
                active={item.isActive}
                alt={`${item.key}_icon`}
              />
            </div>
            <span className='text-sm'>{item.name}</span>
          </Link>
        ))}
        <AnalysisPromptSettings />
        <Link
          href='/construct/models'
          className={cls(
            'flex items-center w-full h-12 px-4 cursor-pointer hover:bg-blue-50/50 dark:hover:bg-blue-900/10 hover:rounded-xl',
            { 'bg-blue-50 rounded-xl text-blue-600 dark:bg-blue-900/20 dark:text-blue-400': isModelActive },
          )}
        >
          <div className='mr-3 flex w-8 items-center justify-center'>
            <Icon component={ModelSvg} className='text-xl' />
          </div>
          <span className='text-sm'>{t('model_manage')}</span>
        </Link>
      </div>

      {/* All Tasks Section */}
      <div className='mt-4 mb-2 px-1'>
        <div className='flex items-center justify-between'>
          <span className='text-xs font-semibold text-gray-400 uppercase tracking-wider'>{t('category_header')}</span>
          <Link href='/conversations' className='inline-flex items-center'>
            <Tooltip title={t('view_all')}>
              <RightOutlined className='text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 cursor-pointer transition-colors text-xs leading-none' />
            </Tooltip>
          </Link>
        </div>
      </div>
      <div className='flex-1 overflow-y-auto min-h-0'>
        {loadingDialogues && dialogueList.length === 0 && categories.length === 0 ? (
          <div className='px-2 pt-2'>
            <Skeleton active title={false} paragraph={{ rows: 4, width: '100%' }} />
          </div>
        ) : (
          <div className='space-y-1'>
            {folders.map(folder => {
              const key = folderKey(folder.id);
              const expanded = expandedFolders.has(key);
              const limit = folderLimits[key] || FOLDER_PAGE_SIZE;
              return (
                <section key={key}>
                  <div
                    className={cls(
                      'group flex items-center gap-1 rounded-lg px-1 py-1 hover:bg-white/50 dark:hover:bg-white/5',
                      {
                        'bg-blue-50/70 dark:bg-blue-900/20':
                          activeFolderId === folder.id && !!(router.query.id || router.query.new),
                      },
                    )}
                  >
                    <button
                      type='button'
                      aria-expanded={expanded}
                      onClick={() =>
                        setExpandedFolders(previous => {
                          const next = new Set(previous);
                          if (next.has(key)) next.delete(key);
                          else next.add(key);
                          return next;
                        })
                      }
                      className='flex flex-1 min-w-0 items-center gap-2 py-1.5 text-left text-gray-700 dark:text-gray-300'
                    >
                      {expanded ? (
                        <DownOutlined className='text-[10px] text-gray-400' />
                      ) : (
                        <RightOutlined className='text-[10px] text-gray-400' />
                      )}
                      {expanded ? (
                        <FolderOpenOutlined className='text-gray-500' />
                      ) : (
                        <FolderOutlined className='text-gray-500' />
                      )}
                      <span title={folder.name} className='flex-1 truncate text-sm font-medium'>
                        {folder.name}
                      </span>
                      <span className='text-[10px] text-gray-400'>{folder.conversations.length}</span>
                    </button>
                    <Tooltip title={t('category_new_chat')}>
                      <button
                        type='button'
                        aria-label={t('category_new_chat')}
                        onClick={() => startConversation(folder.id)}
                        className='w-6 h-6 flex items-center justify-center rounded text-gray-500 hover:text-blue-600 hover:bg-white dark:hover:bg-white/10 flex-shrink-0'
                      >
                        <PlusOutlined className='text-xs' />
                      </button>
                    </Tooltip>
                    {folder.id !== null && (
                      <Dropdown
                        trigger={['click']}
                        menu={{
                          items: [
                            { key: 'rename', label: t('category_rename'), icon: <EditOutlined /> },
                            { key: 'delete', label: t('category_delete'), icon: <DeleteOutlined />, danger: true },
                          ],
                          onClick: ({ key: operation }) => {
                            const category = { id: folder.id!, name: folder.name };
                            if (operation === 'delete') deleteCategory(category);
                            else openCategoryDialog(category);
                          },
                        }}
                      >
                        <button
                          type='button'
                          aria-label={t('category_manage')}
                          className='w-5 h-6 flex items-center justify-center rounded text-gray-500 hover:bg-white dark:hover:bg-white/10 flex-shrink-0'
                        >
                          <MoreOutlined />
                        </button>
                      </Dropdown>
                    )}
                  </div>
                  {expanded && (
                    <div className='ml-3.5 pl-1 border-l border-gray-300/75 dark:border-gray-700 space-y-0.5'>
                      {folder.conversations.length === 0 && (
                        <p className='px-2 py-2 text-[11px] text-gray-400'>{t('category_empty')}</p>
                      )}
                      {folder.conversations.slice(0, limit).map(conv => (
                        <div
                          key={conv.conv_uid}
                          className={cls(
                            'group flex items-start gap-1 px-1.5 py-2 rounded-lg transition-colors hover:bg-[#F1F5F9] dark:hover:bg-theme-dark',
                            { 'bg-white/70 dark:bg-white/10': router.query.id === conv.conv_uid },
                          )}
                        >
                          <Link
                            href={`/?id=${conv.conv_uid}`}
                            className='flex items-start gap-2 flex-1 min-w-0 text-sm'
                          >
                            <MessageOutlined className='text-gray-400 flex-shrink-0 text-xs mt-1' />
                            <div className='flex-1 min-w-0'>
                              <div className='font-medium line-clamp-2 break-words leading-5 text-gray-800 dark:text-gray-200'>
                                {taskPreviews[conv.conv_uid]?.question ||
                                  (typeof conv.user_input === 'string' && questionPreview(conv.user_input)) ||
                                  t('new_task')}
                              </div>
                              {taskPreviews[conv.conv_uid]?.reply && (
                                <div className='mt-1 line-clamp-2 break-words text-xs leading-[18px] text-gray-500 dark:text-gray-400'>
                                  {taskPreviews[conv.conv_uid].reply}
                                </div>
                              )}
                              {conv.gmt_created && (
                                <div className='text-[11px] text-gray-400 mt-0.5'>
                                  {formatRelativeTime(conv.gmt_created)}
                                </div>
                              )}
                            </div>
                          </Link>
                          <Dropdown
                            trigger={['click']}
                            menu={{
                              items: [
                                {
                                  key: 'move',
                                  label: t('category_move'),
                                  icon: <FolderOpenOutlined />,
                                  children: folders.map(target => ({
                                    key: `move:${folderKey(target.id)}`,
                                    label: target.name,
                                    disabled: target.id === conv.category_id,
                                  })),
                                },
                                {
                                  key: 'delete',
                                  label: t('category_delete_chat'),
                                  icon: <DeleteOutlined />,
                                  danger: true,
                                },
                              ],
                              onClick: ({ key: selected }) => {
                                if (selected === 'delete') void handleDeleteDialogue(conv.conv_uid);
                                else if (selected.startsWith('move:')) {
                                  const target = selected.slice(5);
                                  void moveConversation(
                                    conv.conv_uid,
                                    target === 'uncategorized' ? null : Number(target),
                                  );
                                }
                              },
                            }}
                          >
                            <button
                              type='button'
                              aria-label={t('category_move')}
                              className='w-5 h-6 flex-shrink-0 flex items-center justify-center rounded text-gray-400 opacity-0 group-hover:opacity-100 focus:opacity-100 hover:bg-white dark:hover:bg-white/10'
                            >
                              <MoreOutlined />
                            </button>
                          </Dropdown>
                        </div>
                      ))}
                      {folder.conversations.length > limit && (
                        <button
                          type='button'
                          className='px-2 py-2 text-xs text-blue-600 dark:text-blue-400'
                          onClick={() =>
                            setFolderLimits(previous => ({ ...previous, [key]: limit + FOLDER_PAGE_SIZE }))
                          }
                        >
                          {t('category_more')}
                        </button>
                      )}
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </div>

      {/* Bottom: UserBar + toggles */}
      <div className='pt-4 pb-2'>
        <span className={cls('flex items-center w-full h-12 px-4 bg-[#F1F5F9] dark:bg-theme-dark rounded-xl')}>
          <div className='mr-3 w-full'>
            <UserBar />
          </div>
        </span>
        <div className='flex items-center justify-around py-4 mt-2 border-t border-dashed border-gray-200 dark:border-gray-700'>
          <Popover content={mode === 'dark' ? 'Light' : 'Dark'}>
            <div className='flex-1 flex items-center justify-center cursor-pointer text-xl' onClick={handleToggleTheme}>
              {mode === 'dark' ? <Icon component={DarkSvg} /> : <Icon component={SunnySvg} />}
            </div>
          </Popover>
          <Popover content={t('language')}>
            <div className='flex-1 flex items-center justify-center cursor-pointer text-xl' onClick={handleChangeLang}>
              <GlobalOutlined />
            </div>
          </Popover>
          <Popover content={t(isMenuExpand ? 'Close_Sidebar' : 'Show_Sidebar')}>
            <div className='flex-1 flex items-center justify-center cursor-pointer text-xl' onClick={handleToggleMenu}>
              {isMenuExpand ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
            </div>
          </Popover>
        </div>
      </div>
    </div>
  );
}

export default SideBar;
