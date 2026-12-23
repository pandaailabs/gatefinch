mod connection;
mod profile;
mod search;
mod session;
mod team;
mod tools;

use session::Sidecar;

use rmcp::{
    ErrorData, RoleServer, ServerHandler, ServiceExt,
    model::{
        CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams,
        ServerCapabilities, ServerInfo,
    },
    service::RequestContext,
    transport::stdio,
};

impl ServerHandler for Sidecar {
    fn get_info(&self) -> ServerInfo {
        ServerInfo::new(ServerCapabilities::builder().enable_tools().build())
    }
    async fn list_tools(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, ErrorData> {
        Ok(ListToolsResult::with_all_items(tools::tools()))
    }
    async fn call_tool(
        &self,
        req: CallToolRequestParams,
        context: RequestContext<RoleServer>,
    ) -> Result<CallToolResult, ErrorData> {
        Ok(self
            .request(
                &req.name,
                req.arguments.unwrap_or_default(),
                context.ct.cancelled(),
            )
            .await)
    }
}

#[tokio::main]
async fn main() -> Result<(), &'static str> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if matches!(args.as_slice(),[flag] if flag=="--version" || flag=="-V") {
        println!("{} {}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
        return Ok(());
    }
    let service = Sidecar::new(profile::Profile::parse(&args)?);
    service
        .serve(stdio())
        .await
        .map_err(|_| "stdio initialization failed")?
        .waiting()
        .await
        .map_err(|_| "stdio session failed")?;
    Ok(())
}
