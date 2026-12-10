export interface User {
  id: number;
  full_name: string;
  email: string;
  role: string;
  is_active: boolean;
  created_at: string;
  last_login_at?: string | null;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user: User;
}

export interface ProcessingRun {
  id: number;
  dataset_id: number;
  status: string;
  progress_pct: number;
  current_stage?: string | null;
  total_records: number;
  total_columns: number;
  missing_values_count: number;
  duplicate_records: number;
  failure_records: number;
  normal_records: number;
  unique_drives: number;
  date_range_start?: string | null;
  date_range_end?: string | null;
  selected_features_json: string[];
  removed_features_json: { feature: string; reason: string }[];
  outlier_summary_json: Record<string, any>;
  imbalance_summary_json: Record<string, any>;
  final_training_rows: number;
  processed_file_path?: string | null;
  error_message?: string | null;
  started_at: string;
  completed_at?: string | null;
}

export interface ColumnProfile {
  name: string;
  dtype: string;
  role: string;
  missing_count: number;
  missing_pct: number;
}

export interface DatasetInspection {
  inspected_sample_rows?: number;
  row_count: number;
  column_count: number;
  missing_values_count: number;
  duplicate_rows_count: number;
  infinite_values_count: number;
  invalid_rows_count: number;
  failed_drives_count: number;
  healthy_drives_count: number;
  unique_drives_count: number;
  backblaze_detected: boolean;
  target_column?: string | null;
  smart_columns_count: number;
  backblaze_columns_detected: string[];
  column_profiles: ColumnProfile[];
  extracted_filenames?: string[];
  schema_compatibility?: {
    compatible: boolean;
    strategy: string;
    files_with_differences?: string[];
    skipped_files?: { file: string; reason: string }[];
  };
}

export interface Dataset {
  id: number;
  name: string;
  description?: string | null;
  filenames_json: string[];
  source_format: string;
  total_files: number;
  extracted_csv_count: number;
  sheet_names_json: string[];
  selected_sheet?: string | null;
  inspection_summary_json: Partial<DatasetInspection>;
  file_size_bytes: number;
  row_count: number;
  column_count: number;
  status: string;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
  latest_processing_run?: ProcessingRun | null;
  training_run_count: number;
  latest_training_status?: string | null;
  latest_training_at?: string | null;
  saved_algorithms: string[];
  reused_dataset?: boolean;
}

export interface ModelMetrics {
  accuracy: number;
  precision: number | null;
  recall: number | null;
  f1_score: number | null;
  roc_auc: number | null;
  pr_auc: number | null;
  false_alarm_rate: number | null;
  balanced_accuracy?: number | null;
  specificity?: number | null;
  majority_baseline_accuracy?: number | null;
  average_precision?: number | null;
  decision_threshold?: number;
  validation_drives?: number;
  evaluation_drives?: number;
  evaluation_set?: 'held_out_test' | 'selection_validation';
  validation_warning?: string | null;
  threshold_policy?: string;
  validation_samples?: number;
  validation_positives?: number;
  train_samples?: number;
  train_positives?: number;
  confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
  roc_curve: { fpr: number; tpr: number }[];
  pr_curve: { recall: number; precision: number }[];
}

export interface ModelVersion {
  id: number;
  name: string;
  algorithm: string;
  version_tag: string;
  dataset_id?: number | null;
  is_active: boolean;
  status: string;
  selected_features_json: string[];
  feature_importance_json: { feature: string; importance: number; normalized_pct: number }[];
  global_shap_json: { feature: string; mean_abs_shap: number; normalized_pct: number }[];
  metrics_json: ModelMetrics;
  validation_strategy: string;
  prediction_horizon_days: number;
  created_at: string;
}

export interface TrainingRun {
  id: number;
  dataset_id: number;
  status: string;
  progress_pct: number;
  current_stage?: string | null;
  config_json: Record<string, any>;
  recommended_algorithm?: string | null;
  comparison_summary_json: Record<string, any>;
  error_message?: string | null;
  diagnostics?: { code: string; stage: string; message: string; suggested_action: string; algorithm?: string }[];
  cache_hit?: boolean;
  started_at: string;
  completed_at?: string | null;
  lgbm_model?: ModelVersion | null;
  rf_model?: ModelVersion | null;
}

export interface ContributingFeature {
  feature: string;
  shap_value: number;
  abs_shap: number;
  direction: string;
  observed_value: number | string | null;
}

export interface DriveSummary {
  id: number;
  serial_number: string;
  model: string;
  capacity_bytes?: number | null;
  datacenter?: string | null;
  cluster_id?: string | null;
  pod_id?: string | null;
  pod_slot_num?: number | null;
  first_observed_date?: string | null;
  last_observed_date?: string | null;
  observed_failure: boolean;
  failure_date?: string | null;
  risk_score?: number | null;
  failure_probability?: number | null;
  risk_category?: 'LOW' | 'MEDIUM' | 'HIGH' | null;
  prediction_horizon_days?: number | null;
  top_contributing_features: ContributingFeature[];
  recommended_action?: string | null;
}

export interface AlertItem {
  id: number;
  drive_id: number;
  serial_number: string;
  risk_score: number;
  risk_category: string;
  top_attributes_json: ContributingFeature[];
  recommended_action: string;
  status: 'active' | 'acknowledged' | 'resolved';
  is_demo: boolean;
  generated_at: string;
  resolved_at?: string | null;
  resolution_note?: string | null;
}

export interface RecommendationItem {
  id: number;
  drive_id: number;
  serial_number?: string | null;
  drive_model?: string | null;
  risk_score?: number | null;
  priority: 'critical' | 'high' | 'moderate' | 'routine';
  title: string;
  action_summary: string;
  rationale: string;
  triggered_attributes_json: { attribute: string; label: string; observed_value: number; note: string }[];
  status: 'open' | 'in_progress' | 'completed' | 'dismissed';
  created_at: string;
  updated_at: string;
}
