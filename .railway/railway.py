from railway_sdk import define_railway, project, service, volume


@define_railway
def main(ctx=None):
    ragAppVolume = volume("rag-app-volume", { "alerts": { "usage": { "100": {}, "80": {}, "95": {} } }, "allowOnlineResize": True, "region": "ams", "sizeMB": 5000 })
    ragApp = service(
        "rag-app",
        build={
            "buildEnvironment": "V3",
            "builder": "DOCKERFILE",
            "dockerfilePath": "Dockerfile",
            "watchPatterns": [
                "/Dockerfile", "/.dockerignore", "/requirements*.txt", "/*.py",
                "/docs/*.html", "/docs/site.css", "/docs/site.js",
                "/templates/**", "/static/**", "/faqs/*.md",
            ],
        },
        healthcheck="/health",
        healthcheckTimeout=180,
        replicas={ "ams": 1 },
        volumeMounts={ "/data": ragAppVolume },
    )
    return project("rag-app", variables={"managed": False}, resources=[ragApp, ragAppVolume])
