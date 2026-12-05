#pragma once
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <chrono>
#include <iostream>
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

// Adapted from the supplied DTSENC file; originals remain unchanged.
namespace dtshd {
// Publication is Windows-specific; encoding remains standard C++.
class Output {
    std::filesystem::path destination_, directory_, staged_;
    bool preserve_=false;
    std::ofstream stream_;
    static void remove_temporary(const std::filesystem::path& path) noexcept {
        std::error_code ec;
        for (unsigned attempt=0;attempt<21;++attempt) {
            std::filesystem::remove(path,ec);
            if (!ec) return;
            if (attempt<20) std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
        std::cerr<<"Cannot remove temporary path "<<path<<": "<<ec.message()<<'\n';
    }
    [[noreturn]] void failed(const std::string& reason) const {
        throw std::runtime_error(reason+"; temporary output preserved at \""+staged_.string()+"\"");
    }
public:
    explicit Output(const std::filesystem::path& destination)
        : destination_(std::filesystem::absolute(destination)) {
        if (std::filesystem::exists(std::filesystem::symlink_status(destination_)))
            throw std::runtime_error("output already exists");
        directory_=destination_; directory_+=".dtsenc-work";
        if (!std::filesystem::create_directory(directory_))
            throw std::runtime_error("output staging path already exists");
        staged_=directory_/"stream";
        stream_.open(staged_,std::ios::binary);
        if (!stream_) {
            remove_temporary(staged_); remove_temporary(directory_);
            throw std::runtime_error("cannot open output");
        }
    }
    Output(const Output&)=delete;
    Output& operator=(const Output&)=delete;
    ~Output() {
        if (stream_.is_open()) stream_.close();
        if (!preserve_) {
            remove_temporary(staged_);
            remove_temporary(directory_);
        }
    }
    std::ofstream& stream() { return stream_; }
    void finish() {
        // From this point the encoding is complete: never discard it on failure.
        preserve_=true;
        stream_.flush();
        const bool flushed=bool(stream_);
        stream_.close(); // Close even when flushing failed.
        if (!flushed || !stream_ || stream_.is_open()) failed("output flush/close failed");
        DWORD error=ERROR_SUCCESS;
        for (unsigned attempt=0;attempt<21;++attempt) {
            // No REPLACE_EXISTING or COPY_ALLOWED: preserve late destinations,
            // and publish with a same-volume rename, never a partial copy.
            if (MoveFileExW(staged_.c_str(),destination_.c_str(),0)) {
                preserve_=false;
                return;
            }
            error=GetLastError();
            if (attempt==20 || (error!=ERROR_SHARING_VIOLATION &&
                error!=ERROR_LOCK_VIOLATION && error!=ERROR_ACCESS_DENIED)) break;
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
        const char* detail=error==ERROR_SHARING_VIOLATION?"sharing violation (another handle denies rename)":
            error==ERROR_LOCK_VIOLATION?"file lock":error==ERROR_ACCESS_DENIED?"access denied":
            (error==ERROR_FILE_EXISTS || error==ERROR_ALREADY_EXISTS)?"destination already exists":"publication failed";
        failed("cannot finalize output: Win32 error "+std::to_string(error)+" ("+detail+")");
    }
};
}
