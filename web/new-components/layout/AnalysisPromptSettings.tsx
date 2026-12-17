import {
  ANALYSIS_CONCLUSION_MAX_LENGTH,
  getAnalysisPromptPreferences,
  saveAnalysisPromptPreferences,
  type AnalysisPromptPreferences,
} from '@/utils/analysis-prompt-preferences';
import { EditOutlined } from '@ant-design/icons';
import { Form, Input, Modal, Tooltip, message } from 'antd';
import cls from 'classnames';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

export default function AnalysisPromptSettings({ collapsed = false }: { collapsed?: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<AnalysisPromptPreferences>();

  const showSettings = () => {
    form.setFieldsValue(getAnalysisPromptPreferences());
    setOpen(true);
  };

  const save = (values: AnalysisPromptPreferences) => {
    try {
      saveAnalysisPromptPreferences(values);
      setOpen(false);
      message.success(t('analysis_prompt_saved'));
    } catch {
      message.error(t('analysis_prompt_save_failed'));
    }
  };

  return (
    <>
      <Tooltip title={collapsed ? t('Prompt') : ''} placement='right'>
        <button
          type='button'
          aria-label={t('Prompt')}
          aria-haspopup='dialog'
          onClick={showSettings}
          className={cls(
            'flex items-center hover:bg-blue-50/50 dark:hover:bg-blue-900/10',
            collapsed ? 'h-12 w-14 justify-center rounded' : 'h-12 w-full rounded-xl px-4 text-left',
          )}
        >
          <EditOutlined className={cls('text-lg', !collapsed && 'mr-3 w-8')} />
          {!collapsed && <span className='text-sm'>{t('Prompt')}</span>}
        </button>
      </Tooltip>
      <Modal
        title={t('analysis_prompt_title')}
        open={open}
        forceRender
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        okText={t('save')}
        cancelText={t('analysis_prompt_cancel')}
      >
        <Form form={form} layout='vertical' onFinish={save}>
          <Form.Item name='report_conclusion' label={t('analysis_prompt_conclusion')}>
            <Input.TextArea
              rows={4}
              maxLength={ANALYSIS_CONCLUSION_MAX_LENGTH}
              showCount
              placeholder={t('analysis_prompt_conclusion_example')}
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
