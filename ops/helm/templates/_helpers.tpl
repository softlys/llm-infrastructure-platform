{{- define "relay.pod" -}}
automountServiceAccountToken: false
securityContext:
  runAsNonRoot: true
  seccompProfile:
    type: RuntimeDefault
{{- with .Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{- define "relay.container" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end }}

{{- define "relay.apiEnv" -}}
- name: MODE
  value: production
- name: ADMIN_EMAIL
  value: {{ .Values.api.adminEmail | quote }}
- name: ALLOWED_BACKEND_HOSTS
  value: {{ .Values.api.allowedBackendHosts | quote }}
- name: CORS_ORIGINS
  value: {{ .Values.api.corsOrigins | quote }}
- name: MAX_CONCURRENCY
  value: {{ .Values.api.maxConcurrency | quote }}
{{- range $name := list "DATABASE_URL" "REDIS_URL" "ADMIN_PASSWORD" }}
- name: {{ $name }}
  valueFrom:
    secretKeyRef:
      name: {{ required "Set existingSecret to the runtime Secret name" $.Values.existingSecret | quote }}
      key: {{ $name }}
{{- end }}
{{- end }}
