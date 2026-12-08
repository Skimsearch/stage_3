$ErrorActionPreference = "Stop"
mvn clean package -DskipTests
if ($LASTEXITCODE -ne 0) {
    throw "Maven build failed (exit code $LASTEXITCODE)"
}
Write-Host "Build finished: worker/target/worker.jar is ready." -ForegroundColor Green