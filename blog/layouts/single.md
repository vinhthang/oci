# {{ .Title }}

- **Canonical URL:** {{ .Permalink }}
- **Site Index (LLMs):** {{ "llms.txt" | absURL }}
- **Author:** {{ .Params.author | default site.Params.author }}
- **Published:** {{ .Date.Format "2006-01-02" }}{{ if ne (.Lastmod.Format "2006-01-02") (.Date.Format "2006-01-02") }} (Updated: {{ .Lastmod.Format "2006-01-02" }}){{ end }}
{{- with .Description }}
- **Summary:** {{ . }}
{{- end }}
{{- with .Params.tags }}
- **Tags:** {{ delimit . ", " }}
{{- end }}

---

{{ .RawContent -}}
